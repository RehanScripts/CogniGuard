"""On-demand SHAP explanation for XGBoost fraud scores.

Runs TreeExplainer off the hot path only when an analyst requests an explanation via
`POST /admin/explain/{score_id}`.  The live scoring path keeps its deterministic
reason-code explainer.

Import shap lazily so startup is not affected when the package is absent.
"""

from __future__ import annotations

import logging
import uuid as _uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from ..models.scoring import Decision as DecisionRow
from ..models.scoring import RiskScore
from ..models.session import Session as SessionRow
from ..models.transaction import Transaction as TransactionRow
from ..schemas.admin import ShapExplanationOut, ShapFeatureOut
from ..scoring.registry import Registry

logger = logging.getLogger(__name__)


def explain_score(
    score_id: str,
    db: DbSession,
    registry: Registry,
) -> ShapExplanationOut:
    """Return top-10 feature-importance entries for *score_id* + Groq narrative.

    Payments go through the XGBoost model, so they get real SHAP values (`method =
    "tree_shap"`). Logins are scored by the identity/context layer, not by a tree model;
    for those the analyst gets a breakdown of its components, labelled `method =
    "component_breakdown"` because it is indicative, not a SHAP computation.

    Raises ValueError if the score row is not found.
    """
    try:
        sid = _uuid.UUID(score_id)
    except ValueError as exc:
        raise ValueError(f"invalid score_id: {score_id}") from exc

    row = db.get(RiskScore, sid)
    if row is None:
        raise ValueError(f"score {score_id!r} not found")

    if row.entity_type == "login":
        top_features = _login_trust_features(row)
        model_version = row.model_version
        method = "component_breakdown"
    else:
        top_features, model_version = _xgb_shap_features(row, registry, db)
        method = "tree_shap"

    ctx = _build_groq_context(row, db)
    from ..services import groq_explain

    ai_text = groq_explain.generate_shap_explanation(
        [f.model_dump() for f in top_features],
        ctx,
    )
    return ShapExplanationOut(
        score_id=score_id,
        model_version=model_version,
        method=method,
        top_features=top_features,
        ai_explanation=ai_text,
    )


def _login_trust_features(row: RiskScore) -> list[ShapFeatureOut]:
    """Pseudo-SHAP from identity/trust components for login events.

    XGBoost SHAP is meaningless for logins because:
    (a) the model was trained on transaction data — amount/velocity/payee are all 0 for logins.
    (b) behavior_score was hardcoded to 0.5 in training → the model ignores it.

    Instead, decompose the identity-gate (or cold-start) trust score into per-signal
    contributions.  Positive value = pushes risk UP (fraud signal); negative = reduces risk.
    """
    bm = float(row.behavior_match_score) if row.behavior_match_score is not None else None
    bs = float(row.behavior_score) if row.behavior_score is not None else 0.5
    ds = float(row.device_score) if row.device_score is not None else 80.0
    ts = float(row.trust_score) if row.trust_score is not None else None
    final = float(row.final_risk_score) if row.final_risk_score is not None else 50.0

    features: list[ShapFeatureOut] = []

    if bm is not None:
        # Identity match: low match = main fraud signal (positive = risk-pushing)
        sv = round((50.0 - bm) / 100.0, 3)
        features.append(
            ShapFeatureOut(feature="identity_match_%", shap_value=sv, feature_value=round(bm, 1))
        )

        # Composite trust derived from behavior_match × support
        if ts is not None:
            sv = round((30.0 - ts) / 100.0 * 0.5, 3)
            features.append(
                ShapFeatureOut(feature="composite_trust", shap_value=sv, feature_value=round(ts, 1))
            )
    else:
        # Cold-start / no baseline: trust_score IS the driving composite; show as main factor
        if ts is not None:
            sv = round((75.0 - ts) / 100.0, 3)  # 75 = expected trust for clean low-risk login
            features.append(
                ShapFeatureOut(feature="composite_trust", shap_value=sv, feature_value=round(ts, 1))
            )
        # Show how far final score is from the low-risk base (risk_score itself as driver)
        sv_base = round((final - 10.0) / 100.0 * 0.5, 3)
        features.append(
            ShapFeatureOut(
                feature="session_risk_base",
                shap_value=max(sv_base, -0.05),
                feature_value=round(final, 1),
            )
        )

    # Behavioral anomaly: AE/IF score > 0.5 means unusual behaviour
    sv_bs = round((bs - 0.5) * 0.4, 3)
    features.append(
        ShapFeatureOut(feature="behavioral_anomaly", shap_value=sv_bs, feature_value=round(bs, 3))
    )

    # Device trust: low trust = positive risk contribution
    sv_dev = round((50.0 - ds) / 200.0, 3)
    features.append(
        ShapFeatureOut(feature="device_trust", shap_value=sv_dev, feature_value=round(ds, 1))
    )

    return sorted(features, key=lambda f: abs(f.shap_value), reverse=True)


def _xgb_shap_features(
    row: RiskScore, registry: Registry, db: DbSession
) -> tuple[list[ShapFeatureOut], str | None]:
    """TreeExplainer SHAP values (log-odds) for a payment score, averaged over the
    calibrated classifier's cross-validation folds."""
    from training.train_xgboost import FEATURE_COLUMNS

    loaded = _load_xgb(registry)
    if loaded is None:
        raise ValueError("xgboost_txn model not loaded in registry")
    features = _stored_features(row, db)

    import numpy as np  # noqa: PLC0415
    import shap  # noqa: PLC0415 -- heavy, analyst-only

    x = np.array([[float(features.get(c, 0.0)) for c in FEATURE_COLUMNS]])
    folds = getattr(loaded.model, "calibrated_classifiers_", None)
    trees = [f.estimator for f in folds] if folds else [loaded.model]
    values = np.mean([shap.TreeExplainer(t).shap_values(x)[0] for t in trees], axis=0)

    ranked = sorted(zip(FEATURE_COLUMNS, values), key=lambda p: abs(p[1]), reverse=True)
    return [
        ShapFeatureOut(
            feature=name, shap_value=round(float(v), 4), feature_value=float(features.get(name, 0))
        )
        for name, v in ranked
    ], loaded.version


def _stored_features(row: RiskScore, db: DbSession) -> dict[str, float]:
    """The feature vector saved with the payment. Continuous re-scoring has no payment, so
    behaviour is the only input that was not zero."""
    txn = db.get(TransactionRow, row.entity_id) if row.entity_id else None
    stored = (txn.decision_reason or {}).get("model_features") if txn is not None else None
    if stored:
        return stored
    if txn is not None:
        raise ValueError("this payment predates stored model features and cannot be explained")
    return {"behavior_score": float(row.behavior_score or 0.0)}


def _build_groq_context(row: RiskScore, db: DbSession) -> dict:
    """Assemble full scoring context from DB joins for the Groq analyst prompt."""
    ctx: dict = {
        "entity_type": row.entity_type,
        "risk_score": float(row.final_risk_score or 0.0),
        "risk_band": row.risk_band,
        "behavior_score": float(row.behavior_score) if row.behavior_score is not None else None,
        "device_score": float(row.device_score) if row.device_score is not None else None,
        "trust_score": float(row.trust_score) if row.trust_score is not None else None,
        "behavior_match": (
            float(row.behavior_match_score) if row.behavior_match_score is not None else None
        ),
        "behavior_score_source": row.behavior_score_source,
    }

    # Linked Decision row (carries action, reason_codes, required_factors)
    dec = db.scalar(select(DecisionRow).where(DecisionRow.risk_score_id == row.score_id))
    if dec:
        ctx["action"] = dec.action
        raw_rc = dec.reason_codes or []
        ctx["reason_codes"] = [
            rc.get("code", str(rc)) if isinstance(rc, dict) else str(rc) for rc in raw_rc
        ]
        raw_factors = dec.required_factors or []
        ctx["required_factors"] = raw_factors if isinstance(raw_factors, list) else []

    # Transaction-specific context (amount, payee, amplifiers)
    txn: TransactionRow | None = None
    if row.entity_type == "transaction" and row.entity_id:
        try:
            txn = db.get(TransactionRow, _uuid.UUID(str(row.entity_id)))
        except Exception:
            txn = None
        if txn:
            ctx["amount"] = float(txn.amount) if txn.amount is not None else None
            ctx["transfer_type"] = txn.transfer_type
            ctx["channel"] = txn.channel
            ctx["is_new_payee"] = bool(txn.is_new_payee)
            dr = txn.decision_reason or {}
            raw_amps = dr.get("amplifiers", [])
            ctx["amplifiers"] = [
                a.get("code", str(a)) if isinstance(a, dict) else str(a) for a in raw_amps
            ]

    # Session / geo context
    session_id: _uuid.UUID | None = None
    if row.entity_type == "login" and row.entity_id:
        try:
            session_id = _uuid.UUID(str(row.entity_id))
        except Exception:
            pass
    elif txn is not None and txn.session_id:
        try:
            session_id = _uuid.UUID(str(txn.session_id))
        except Exception:
            pass

    if session_id:
        sess = db.get(SessionRow, session_id)
        if sess:
            ctx["geo_city"] = sess.geo_city
            ctx["geo_country"] = sess.geo_country
            ctx["is_vpn"] = bool(sess.is_vpn)

    return ctx


def _load_xgb(registry: Registry) -> Any | None:
    try:
        return registry.get("xgboost_txn")
    except Exception:
        return None
