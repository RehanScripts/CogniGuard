"""Per-user identity verification scorer.

Turns CogniGuard from a *global* genuine-human anomaly detector into a *per-user*
identity **verifier**: it measures how far the live 9-dim behavior vector sits from the
*claimed* user's own enrolled baseline (robust per-feature z over median/MAD), calibrates
that distance to a [0,1] identity anomaly through the shared calibration logistic, and
folds the resulting behavior-match into an identity-gated Trust Score.

This is the signal that separates two genuine humans -- something the
global LSTM Autoencoder cannot do, since it reconstructs *every* genuine human well. The
AE's genuineness score stays fully active as the *coherence* term in the Trust Score (and
still feeds XGBoost on the payment path): identity is added **alongside** the AE, never
instead of it. It is also strictly
**verification, not identification** -- we only ever load the claimed username's baseline
and ask "is this that enrolled human?", never "who is this?".

Pure functions + frozen dataclasses, mirroring `isolation_forest.py`'s shape and reusing
`scoring/calibration.py`'s logistic. No I/O here -- the baseline JSON is loaded by
`feature_reader` and parsed via `parse_identity_baseline`; it is written only by the
data-driven enrollment service (`services/enrollment.py`), never seeded/hardcoded.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from training.train_isolation_forest import BEHAVIOR_COLUMNS

from . import calibration
from .calibration import CalibrationParams

EPS = 1e-9
MAD_TO_STD = 1.4826  # MAD -> std consistency constant for a normal distribution

# Per-dimension z cap: prevents one noisy sensor (e.g. accelerometer variance that
# naturally changes with phone orientation) from exploding to a literal-infinity
# distance and collapsing behavior_match to ~0% for a legitimate enrolled user. Capped
# rather than uncapped, but high enough that a single wildly-anomalous dimension (an
# impostor who differs on only that feature) still dominates the RMS over all 9 dims —
# a cap of 3σ diluted the RMS so much a single-dim mismatch could never escalate past
# a "low" match (sqrt(9²/9) == 3 total, regardless of how far off that one dim was).
_Z_CAP = 15.0

# Smallest spread, relative to the median, that enrollment may claim for a dimension. Pointer
# speed depends on what was on the page as much as on whose hand it was. The rhythm figure is
# itself a standard deviation estimated from ~20 key gaps, so it wobbles by about 1/sqrt(2n),
# 15%, even for someone who types identically every time.
_MIN_RELATIVE_SPREAD = {"mouse_velocity_mean": 0.5, "typing_rhythm_std": 0.15}

SELF_DISTANCE_MARGIN = 1.3
SCALE_FLOOR_RATIO = 0.35
MIN_THRESHOLD = 1.5  # typical deviations below this are never held against anyone

# Dimensions that only carry information when their input channel was used. A customer
# reading their balance produces no keystrokes; those zeros are "nothing measured", not
# "types infinitely slowly", and must not count against them.
_CHANNEL_DIMS: tuple[frozenset[str], ...] = (
    frozenset({"typing_speed", "key_latency_avg", "typing_rhythm_std", "hold_time_avg"}),
    frozenset({"swipe_velocity_norm", "swipe_angle_dev", "touch_pressure_avg"}),
    frozenset({"mouse_velocity_mean"}),
    frozenset({"acceleration_variance"}),
)


def observed_dims(vector: Sequence[float]) -> frozenset[str]:
    """Dimension names whose input channel produced any data in this vector."""
    values = dict(zip(BEHAVIOR_COLUMNS, vector))
    observed: set[str] = set()
    for dims in _CHANNEL_DIMS:
        if any(values.get(d, 0.0) != 0.0 for d in dims):
            observed |= dims
    return frozenset(observed)


def identity_baseline_key(user_id: str) -> str:
    return f"behavior:{user_id}:identity_baseline"


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


@dataclass(frozen=True)
class IdentityBaseline:
    """A user's enrolled identity profile (written by `enrollment.finalize()`).

    `stats` maps each `BehaviorFeatures` dim name -> (median, MAD) over the user's own
    enrollment sessions; `distance_calib` is the identity-distance calibration fit from
    that same user's genuine self-distances (so a genuine login calibrates below 0.5 and
    an impostor above)."""

    stats: dict[str, tuple[float, float]]
    distance_calib: CalibrationParams
    count: int
    enrolled_at: str


def build_identity_baseline(
    stats: Mapping[str, tuple[float, float]],
    distance_calib: CalibrationParams,
    *,
    count: int,
    enrolled_at: str,
) -> dict[str, Any]:
    """JSON-able dict for the `behavior:{uid}:identity_baseline` Redis key. The single
    source of the on-the-wire shape `parse_identity_baseline` reads back."""
    return {
        "stats": {name: {"median": m, "mad": d} for name, (m, d) in stats.items()},
        "distance_calib": {
            "scale": distance_calib.scale,
            "threshold": distance_calib.threshold,
            "temperature": distance_calib.temperature,
        },
        "count": count,
        "enrolled_at": enrolled_at,
    }


def parse_identity_baseline(raw: str | bytes) -> IdentityBaseline | None:
    """Parse the Redis JSON written by `enrollment.finalize()`. Returns None on any
    malformed/empty blob (treated as not-yet-enrolled / cold-start, never an error)."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    raw_stats = data.get("stats")
    if not isinstance(raw_stats, dict) or not raw_stats:
        return None
    stats: dict[str, tuple[float, float]] = {}
    for name, entry in raw_stats.items():
        if isinstance(entry, dict) and "median" in entry and "mad" in entry:
            stats[name] = (float(entry["median"]), float(entry["mad"]))
    if not stats:
        return None
    calib_raw = data.get("distance_calib", {})
    distance_calib = CalibrationParams(
        scale=float(calib_raw.get("scale", 1.0)),
        threshold=float(calib_raw.get("threshold", 0.5)),
        temperature=float(calib_raw.get("temperature", 1.0)),
    )
    return IdentityBaseline(
        stats=stats,
        distance_calib=distance_calib,
        count=int(data.get("count", 0)),
        enrolled_at=str(data.get("enrolled_at", "")),
    )


def identity_distance(vector: Sequence[float], baseline: IdentityBaseline) -> float:
    """RMS robust-z distance of the live 9-dim vector from the enrolled baseline.

    Robust-z (median/MAD) rather than Mahalanobis because live enrollment yields few,
    noisy samples -- MAD is outlier-resistant and needs no stable covariance matrix. Only
    dims the baseline actually carries are scored (a web-enrolled user has 0/0 stats for
    the mobile-only touch/accel dims; the live web vector is 0 there too, so they
    contribute ~0 and don't distort the distance)."""
    squares: list[float] = []
    observed = observed_dims(vector)
    for name, x in zip(BEHAVIOR_COLUMNS, vector):
        stat = baseline.stats.get(name)
        if stat is None or name not in observed:
            continue
        median, mad = stat
        scale = MAD_TO_STD * mad
        if scale < EPS:
            # Degenerate dim: enrollment observed no spread here, so there is no robust-z
            # denominator. A constant-valued feature must NOT dominate the distance to
            # infinity on any live deviation -- that's the bug that false-blocked genuine
            # logins against a synthetic baseline carrying `mad=0` (e.g. hold_time always
            # 80ms). If the dim is also centred at 0 it carries no identity information at
            # all (a web-enrolled baseline's mobile-only swipe/touch dims) -> skip it,
            # rather than let a nonzero live value explode the distance on a pure channel
            # difference. Otherwise fall back to a magnitude-relative scale (mirroring
            # `fit_distance_calibration`'s degenerate-scale guard) for a bounded z.
            if abs(median) < EPS:
                continue
            scale = abs(median) * 0.25
        # Ten logins in one sitting are far more alike than the same person next week.
        scale = max(scale, _MIN_RELATIVE_SPREAD.get(name, 0.05) * abs(median))
        z = (x - median) / scale
        squares.append(min(z * z, _Z_CAP * _Z_CAP))
    if not squares:
        return 0.0
    return math.sqrt(sum(squares) / len(squares))


def is_comparable(vector: Sequence[float], baseline: IdentityBaseline) -> bool:
    """Whether the vector shares at least one informative dimension with the baseline. A
    web-enrolled user on their phone, or an idle session, has nothing to compare."""
    observed = observed_dims(vector)
    return any(
        name in observed and (abs(median) >= EPS or mad >= EPS)
        for name, (median, mad) in baseline.stats.items()
    )


def identity_anomaly(vector: Sequence[float], baseline: IdentityBaseline) -> float:
    """Calibrated identity anomaly [0,1]: 0 == matches the enrolled user, 1 == far from
    them. Reuses the shared calibration logistic via `calibrate_distance`."""
    distance = identity_distance(vector, baseline)
    return calibration.calibrate_distance(distance, baseline.distance_calib)


def behavior_match_score(vector: Sequence[float], baseline: IdentityBaseline) -> float:
    """0..100 display score -- how well the live behavior matches the enrolled user
    (100 == perfect match). The PRIMARY identity signal that separates the owner from an impostor.
    """
    return round(100.0 * (1.0 - identity_anomaly(vector, baseline)), 1)


def env_consistency(
    *, geo_change: bool, new_device: bool, vpn: bool, weights: Mapping[str, float]
) -> float:
    """0..100 environment-consistency score; each anomalous context flag subtracts its
    policy-configured penalty weight. Weights from policy."""
    penalty = (
        weights.get("geo_change", 0.0) * float(geo_change)
        + weights.get("new_device", 0.0) * float(new_device)
        + weights.get("vpn", 0.0) * float(vpn)
    )
    return _clamp(100.0 - 100.0 * penalty, 0.0, 100.0)


@dataclass(frozen=True)
class TrustComponents:
    behavior_match: float | None  # None on cold-start (no enrolled baseline yet)
    genuineness: float
    device_trust: float
    env_consistency: float
    support: float
    trust_score: float
    identity_risk: float


def compute_trust(
    *,
    behavior_match: float | None,
    genuineness: float,
    device_trust: float,
    env_consistency: float,
    support_weights: Mapping[str, float],
) -> TrustComponents:
    """Identity-gated multiplicative Trust Score.

    `support` is the weighted composite of the supporting signals (AE genuineness +
    device trust + env consistency). Identity match is the multiplicative *anchor*:
    `trust = (behavior_match/100) * support`. So strong device/AE can never *rescue* a
    poor identity match (impostor ~0.25x85 -> ~21, very_high), but a weak
    AE/device/geo *can* pull a genuine match down. On cold-start (no baseline yet,
    `behavior_match is None`) the identity gate is inactive and `trust = support`, biasing
    to `verify`, never block. All weights from policy."""
    w_ae = support_weights.get("genuineness", 0.0)
    w_dev = support_weights.get("device", 0.0)
    w_env = support_weights.get("env", 0.0)
    support = _clamp(
        w_ae * genuineness + w_dev * device_trust + w_env * env_consistency, 0.0, 100.0
    )
    if behavior_match is None:
        trust = round(support, 1)
    else:
        trust = round((behavior_match / 100.0) * support, 1)
    return TrustComponents(
        behavior_match=behavior_match,
        genuineness=round(genuineness, 1),
        device_trust=round(device_trust, 1),
        env_consistency=round(env_consistency, 1),
        support=round(support, 1),
        trust_score=trust,
        identity_risk=round(100.0 - trust, 1),
    )


def fit_distance_calibration(self_distances: Sequence[float]) -> CalibrationParams:
    """Fit the identity-distance calibration from a user's own enrollment self-distances
    (used by `enrollment.finalize()`; lives here so the distance math stays in one module).

    The 0.5 point sits a margin above the 90th percentile of the enrollment distances,
    because ten sessions captured close together understate how much a person varies from
    day to day. The margin and the spread floor were chosen on the CMU keystroke benchmark
    (`training/evaluate.py`): they trade a few more undetected impostors for far fewer
    genuine customers being challenged. Move them towards 1.0 for a stricter bank."""
    vals = sorted(float(d) for d in self_distances)
    if not vals:
        return calibration.default_calibration()
    n = len(vals)
    # 90th-percentile threshold (nearest-rank); with very few samples this lands on the
    # worst genuine self-distance, which is the conservative choice.
    idx = max(0, min(n - 1, int(math.ceil(0.9 * n)) - 1))
    threshold = max(vals[idx] * SELF_DISTANCE_MARGIN, MIN_THRESHOLD)
    median = vals[n // 2] if n % 2 else 0.5 * (vals[n // 2 - 1] + vals[n // 2])
    mad = sorted(abs(v - median) for v in vals)
    mad_val = mad[n // 2] if n % 2 else 0.5 * (mad[n // 2 - 1] + mad[n // 2])
    scale = MAD_TO_STD * mad_val
    # Always floor the scale relative to the threshold (not just on the degenerate
    # MAD==0 case): a short, low-noise enrollment (typical of a demo) yields both a
    # tiny MAD and a tiny threshold, which otherwise fits a near-step-function -- any
    # live deviation beyond "basically identical" saturates the logistic straight to
    # 0/1, collapsing the medium/high bands into an instant low->very_high cliff. A
    # proportional floor keeps a ~1.5x-threshold deviation (moderate drift --
    # odd rhythm, mild duress) in the graded medium/high range while a ~3x-threshold
    # deviation (wholesale impostor/emulator) still saturates to very_high. The 0.1
    # absolute floor covers the edge case of all-identical self-distances (threshold
    # itself near 0).
    scale = max(scale, threshold * SCALE_FLOOR_RATIO, 0.1)
    return CalibrationParams(scale=scale, threshold=threshold, temperature=1.0)
