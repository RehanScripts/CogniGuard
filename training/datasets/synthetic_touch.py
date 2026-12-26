"""Synthetic touch and motion sessions, in the shape of the HMOG feature table.

    python -m training.datasets.synthetic_touch

HMOG's licence does not allow redistribution, so the repository ships this stand-in instead.
Only the population-level spread below was taken from the real data (100 people, 24 sessions
each); no row describes a participant. With your own copy of HMOG, save the per-session
features as `SAMPLE_DATA/hmog_features.csv` and `load_datasets` will use that file instead.
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd

SEED = 20260626
SUBJECTS, SESSIONS = 100, 24
DEFAULT_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..", "SAMPLE_DATA", "synthetic_touch_sessions.csv"
)


def generate(seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    subject = np.repeat(np.arange(1, SUBJECTS + 1), SESSIONS)
    n = len(subject)
    walking = np.tile(np.arange(SESSIONS) % 2 == 1, SUBJECTS)

    def spread(between: float, within: float) -> np.ndarray:
        """A person's own habit plus how much they vary from one session to the next."""
        habit = rng.normal(0, between, SUBJECTS)[subject - 1]
        return habit + rng.normal(0, within, n)

    velocity = np.exp(6.73 + spread(0.25, 0.51))  # px/s
    angle = np.clip(1.20 + spread(0.18, 0.48), 0.01, np.pi)  # radians
    accel = np.exp(np.where(walking, np.log(0.37), np.log(0.056)) + spread(0.30, 0.75))
    return pd.DataFrame(
        {
            "subject_id": subject,
            "session_id": np.tile(np.arange(1, SESSIONS + 1), SUBJECTS),
            "gesture_scenario": np.where(walking, 2, 1),  # 1 sitting, 2 walking
            "swipe_velocity_norm": velocity.round(3),
            "swipe_angle_dev": angle.round(5),
            "acceleration_variance": accel.round(6),
        }
    )


if __name__ == "__main__":
    frame = generate()
    frame.to_csv(DEFAULT_PATH, index=False)
    print(f"wrote {len(frame)} sessions of {SUBJECTS} synthetic people")
