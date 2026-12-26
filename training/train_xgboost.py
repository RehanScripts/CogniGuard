"""Supervised XGBoost fraud classifier: the second stage of the scoring stack.

Trains on ``SAMPLE_DATA/synthetic_transactions.csv`` (see ``datasets/synthetic_txn.py``).
Each row pairs transaction context with a ``behavior_score``, the same [0,1] anomaly value
the behavioural models produce online, so the classifier genuinely learns to combine the
two. Payers are split by group: no payer appears in both train and test.

The metrics logged here describe *synthetic* data. They show the pipeline learns the
injected patterns; they are not an estimate of real-world fraud detection performance.

Runnable standalone:  python -m training.train_xgboost
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import os

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import GroupShuffleSplit
from xgboost import XGBClassifier

from app.config import settings
from training import registry, s3_io

logger = logging.getLogger("cogniguard.train_xgboost")

FEATURE_COLUMNS = [
    "amount",
    "amount_zscore",
    "velocity_1h",
    "velocity_24h",
    "amount_sum_24h",
    "is_new_payee",
    "beneficiary_risk",
    "odd_time",
    "behavior_score",
]
# More anomalous behaviour, a more unusual amount, a burst of payments or a new payee must
# never *lower* the score. Raw rupee amounts stay unconstrained: they depend on the payer.
MONOTONE_CONSTRAINTS = {
    "amount_zscore": 1,
    "velocity_1h": 1,
    "is_new_payee": 1,
    "beneficiary_risk": 1,
    "odd_time": 1,
    "behavior_score": 1,
}
TEST_FRACTION = 0.25


def prepare(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    return df[FEATURE_COLUMNS].astype(float).to_numpy(), df["label"].to_numpy(int)


def split_by_payer(df: pd.DataFrame, *, seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    splitter = GroupShuffleSplit(n_splits=1, test_size=TEST_FRACTION, random_state=seed)
    train_idx, test_idx = next(splitter.split(df, groups=df["payer_id"]))
    return df.iloc[train_idx], df.iloc[test_idx]


def build_model(*, monotone: bool = True) -> CalibratedClassifierCV:
    base = XGBClassifier(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.08,
        subsample=0.9,
        min_child_weight=2,
        eval_metric="logloss",
        random_state=42,
        n_jobs=1,
        monotone_constraints=(
            tuple(MONOTONE_CONSTRAINTS.get(c, 0) for c in FEATURE_COLUMNS) if monotone else None
        ),
    )
    return CalibratedClassifierCV(base, method="sigmoid", cv=3)


def evaluate(train: pd.DataFrame, test: pd.DataFrame, *, drop: str | None = None) -> dict:
    """Held-out ROC-AUC / PR-AUC. ``drop`` neutralises one feature for ablation."""
    train, test = train.copy(), test.copy()
    if drop:
        train[drop], test[drop] = 0.5, 0.5
    x_train, y_train = prepare(train)
    x_test, y_test = prepare(test)
    p = build_model().fit(x_train, y_train).predict_proba(x_test)[:, 1]
    return {
        "roc_auc": float(roc_auc_score(y_test, p)),
        "pr_auc": float(average_precision_score(y_test, p)),
    }


def main(*, stage: str = "production") -> dict:
    df = s3_io.read_parquet("training/txn/transactions.parquet")
    train, test = split_by_payer(df)
    held_out = evaluate(train, test)
    ablation = evaluate(train, test, drop="behavior_score")
    logger.info("held-out (synthetic): %s | without behavior_score: %s", held_out, ablation)

    x, y = prepare(df)
    model = build_model().fit(x, y)  # ship a model fitted on every row

    version = f"xgboost_txn@{dt.date.today().isoformat()}"
    artifact_uri = s3_io.write_joblib(
        model,
        f"models/xgboost_txn/{version}/model.joblib",
        local_path=os.path.join(settings.model_dir, "xgboost_txn", version, "model.joblib"),
    )
    metrics = {
        "dataset": "synthetic",
        **held_out,
        "pr_auc_without_behavior": ablation["pr_auc"],
        "test_fraud_rate": float(test["label"].mean()),
        "n_train": len(train),
        "n_test": len(test),
        "n_positive": int(y.sum()),
        "calibrated": True,
        "feature_columns": FEATURE_COLUMNS,
    }
    registry.register_model(
        model_name="xgboost_txn",
        model_type="XGBClassifier+sigmoid",
        version=version,
        artifact_uri=artifact_uri,
        metrics=metrics,
        stage=stage,
    )
    return {"version": version, "artifact_uri": artifact_uri, **metrics}


if __name__ == "__main__":
    logging.basicConfig(level="INFO")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stage",
        choices=["staging", "production"],
        default="production",
        help="register the trained model as a challenger (staging) or champion (production)",
    )
    args = parser.parse_args()
    for key, value in main(stage=args.stage).items():
        print(f"{key}: {value}")
