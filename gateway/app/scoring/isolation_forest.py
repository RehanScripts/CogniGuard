"""Isolation Forest -> Behavior_Score.

`decision_function` is sklearn's convention: higher = more normal. We flip the sign and
squash through a logistic so Behavior_Score lands in [0,1] with 0 = very normal, 1 = very
anomalous -- the polarity XGBoost/explain expect.
"""

from __future__ import annotations

import json
import math
from typing import Any, Mapping, Sequence

from redis import Redis

from training.train_isolation_forest import BEHAVIOR_COLUMNS

from . import calibration
from .calibration import CalibrationParams

EPS = 1e-9


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def load_baseline(user_id: str, *, redis: Redis) -> dict[str, tuple[float, float]] | None:
    """Read behavior:{id}:baseline (Flink-written JSON, BEHAVIOR_COLUMNS-named). Returns
    {feature: (mean, std)} for whichever dims are present, or None if absent (cold-start /
    new user)."""
    raw = redis.get(f"behavior:{user_id}:baseline")
    if not raw:
        return None
    acc = json.loads(raw)
    baseline = acc.get("_baseline", {})
    out: dict[str, tuple[float, float]] = {}
    for name in BEHAVIOR_COLUMNS:
        if name in baseline:
            out[name] = (baseline[name], baseline.get(f"{name}_std", 0.0))
    return out or None


_MAX_Z = 10.0
_MIN_RELATIVE_STD = 0.05


def to_population_space(
    vector: Sequence[float],
    baseline: dict[str, tuple[float, float]] | None,
    population: Mapping[str, tuple[float, float]],
) -> list[float]:
    """Re-express a user's deviation from their *own* baseline on the population scale the
    forest was trained on: matching yourself lands at the population centre, being 4 sigma
    from yourself lands 4 population-sigmas out. The deviation is folded (|z|) because the
    pooled training set pads the channel a dataset doesn't measure with zeros, so "much
    lower than usual" would otherwise look like an ordinary row. Dimensions the population never
    measured
    (mouse, pressure) or this event didn't produce stay at the training constant 0."""
    out = []
    for name, x in zip(BEHAVIOR_COLUMNS, vector):
        if name not in population or x == 0.0:
            out.append(0.0)
            continue
        mean, std = (baseline or {}).get(name, (0.0, 0.0))
        if mean == 0.0:
            out.append(x)
            continue
        z = (x - mean) / max(std, _MIN_RELATIVE_STD * abs(mean), EPS)
        pop_mean, pop_std = population[name]
        out.append(pop_mean + min(_MAX_Z, abs(z)) * pop_std)
    return out


def standardize(
    vector: Sequence[float], baseline: dict[str, tuple[float, float]] | None
) -> list[float]:
    """z-score each dim that has a baseline entry; passthrough dims without one. Only used
    for models saved without population statistics."""
    if not baseline:
        return list(vector)
    out = []
    for name, x in zip(BEHAVIOR_COLUMNS, vector):
        if name in baseline:
            mean, std = baseline[name]
            out.append((x - mean) / max(std, EPS))
        else:
            out.append(x)
    return out


def behavior_score(
    vector: Sequence[float], *, model: Any, baseline: dict[str, tuple[float, float]] | None = None
) -> float:
    """[0,1] anomaly score. `model` is a loaded sklearn IsolationForest (injected --
    callers get it from registry.get("isolation_forest").model). `baseline`, when given,
    standardizes the vector against the user's behavior:{id}:baseline first; otherwise
    the global prior (the model itself) covers cold-start."""
    population = getattr(model, "cogniguard_population_", None)
    x = (
        to_population_space(vector, baseline, population)
        if population
        else standardize(vector, baseline)
    )
    raw = float(model.decision_function([x])[0])  # higher = more normal
    fitted = getattr(model, "cogniguard_calibration_", None)
    if fitted:
        return calibration.calibrate_if(raw, CalibrationParams(**fitted))
    return _sigmoid(-raw)
