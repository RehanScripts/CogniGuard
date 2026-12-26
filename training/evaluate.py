"""Measures the models *as they are deployed* and writes docs/model-evaluation.md.

    python -m training.evaluate          # needs the CMU and synthetic parquet partitions

* Identity check: the per-user scorer in `app/scoring/identity.py`, on the public CMU
  keystroke benchmark. Each of 51 people enrols with 10 repetitions, exactly like a
  customer; genuine attempts come from later sessions, impostor attempts from everyone else
  typing the same password.
* Autoencoder: can it tell human windows from scripted and distorted
  input? That is its job here. It is not asked to tell two people apart.
* Fraud model: held-out payers of the *synthetic* transaction set, with and without the
  behaviour score.

`benchmark.py` is the older offline model bake-off; this file is about what ships.
"""

from __future__ import annotations

import datetime as dt
import os

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score, roc_curve

from app.scoring import autoencoder, identity
from app.scoring.registry import Registry
from app.scoring.stack import map_band
from app.services import enrollment
from app.services.policy import DEFAULT_POLICY
from training import s3_io, train_xgboost
from training.datasets import cmu
from training.train_isolation_forest import BEHAVIOR_COLUMNS, CMU_COLUMNS

SEED = 0
ENROLL_SESSIONS = 10
BANDS = ("low", "medium", "high", "very_high")
OUT = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "docs", "model-evaluation.md"))


def _eer(genuine: np.ndarray, impostor: np.ndarray) -> float:
    y = np.r_[np.zeros(len(genuine)), np.ones(len(impostor))]
    fpr, tpr, _ = roc_curve(y, np.r_[genuine, impostor])
    i = np.argmin(np.abs(fpr - (1 - tpr)))
    return float((fpr[i] + 1 - tpr[i]) / 2)


def _band_shares(match: np.ndarray, *, device_trust: float, env: float) -> list[float]:
    """What the login page would do: match -> trust -> risk -> band, with default policy."""
    support = DEFAULT_POLICY["trust_weights"]["support"]
    bands = []
    for m in match:
        trust = identity.compute_trust(
            behavior_match=float(m),
            genuineness=98.0,
            device_trust=device_trust,
            env_consistency=env,
            support_weights=support,
        )
        bands.append(map_band(trust.identity_risk, DEFAULT_POLICY["thresholds"]))
    return [bands.count(b) / len(bands) for b in BANDS]


def evaluate_identity(behavior: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED)
    people = {}
    for subject, g in behavior.sort_values(["sessionIndex", "rep"]).groupby("subject"):
        rows = np.zeros((len(g), len(BEHAVIOR_COLUMNS)))
        for c in CMU_COLUMNS:
            rows[:, BEHAVIOR_COLUMNS.index(c)] = g[c].to_numpy(float)
        people[subject] = rows

    genuine, impostor = [], []
    for subject, rows in people.items():
        # CMU people first meet the password in session 1; enrol once they know it.
        enrol = rows[100:200][np.linspace(0, 99, ENROLL_SESSIONS).astype(int)].tolist()
        stats = enrollment._fit_baseline_stats(enrol)
        probe = identity.IdentityBaseline(stats, identity.CalibrationParams(1, 1), 0, "")
        calib = identity.fit_distance_calibration(
            [identity.identity_distance(v, probe) for v in enrol]
        )
        baseline = identity.IdentityBaseline(stats, calib, len(enrol), "")
        later = rows[200:][rng.integers(0, len(rows) - 200, 40)]
        genuine += [identity.behavior_match_score(v, baseline) for v in later]
        for other, theirs in people.items():
            if other != subject:
                v = theirs[rng.integers(0, len(theirs))]
                impostor.append(identity.behavior_match_score(v, baseline))
    g, i = np.array(genuine), np.array(impostor)
    y = np.r_[np.zeros(len(g)), np.ones(len(i))]
    return {
        "people": len(people),
        "n_genuine": len(g),
        "n_impostor": len(i),
        "eer": _eer(-g, -i),
        "auc": float(roc_auc_score(y, -np.r_[g, i])),
        "genuine": _band_shares(g, device_trust=75, env=100),
        "impostor_known_device": _band_shares(i, device_trust=75, env=100),
        "impostor_new_device": _band_shares(i, device_trust=35, env=60),
    }


def evaluate_autoencoder(behavior: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED)
    session = Registry().get("lstm_autoencoder").model
    windows, masks = cmu.sequence_frames(behavior, seq_len=16, stride=16, min_seq=4)
    pick = rng.permutation(len(windows))[:400]
    windows, masks = windows[pick], masks[pick]

    def errors(w):
        return np.array(
            [autoencoder.reconstruction_error(x, model=session, mask=m) for x, m in zip(w, masks)]
        )

    typing = [BEHAVIOR_COLUMNS.index(c) for c in CMU_COLUMNS]
    bot = windows.copy()
    bot[:, :, typing] = np.array([45.0, 8.0, 0.5, 12.0], np.float32)
    slowed = windows.copy()
    slowed[:, :, typing] *= np.array([0.3, 4.0, 4.0, 2.5], np.float32)
    human = errors(windows)

    def auc(w):
        y = np.r_[np.zeros(len(human)), np.ones(len(w))]
        return float(roc_auc_score(y, np.r_[human, errors(w)]))

    return {"n": len(windows), "bot": auc(bot), "remote": auc(slowed)}


def _pct(values: list[float]) -> str:
    return " | ".join(f"{100 * v:.0f}%" for v in values)


def main() -> str:
    behavior = s3_io.read_parquet("training/cmu/behavior.parquet")
    txn = s3_io.read_parquet("training/txn/transactions.parquet")
    ident = evaluate_identity(behavior)
    ae = evaluate_autoencoder(behavior)
    train, test = train_xgboost.split_by_payer(txn)
    full = train_xgboost.evaluate(train, test)
    ablated = train_xgboost.evaluate(train, test, drop="behavior_score")

    report = f"""# Model evaluation

Generated by `python -m training.evaluate` on {dt.date.today().isoformat()}. These numbers
describe the scorers exactly as the gateway runs them.

## 1. Is this the same person typing?

Per-user identity check (`app/scoring/identity.py`) on the public
[CMU keystroke benchmark](https://www.cs.cmu.edu/~keystroke/): {ident['people']} people,
{ENROLL_SESSIONS} enrolment repetitions each, {ident['n_genuine']:,} genuine and
{ident['n_impostor']:,} impostor attempts. Impostors type the correct password.

| Metric | Value |
|---|---|
| Equal error rate | **{100 * ident['eer']:.1f}%** |
| ROC-AUC | {ident['auc']:.3f} |

What that means at login with the default policy:

| Who | No challenge (low) | One-time code (medium) | Strong check (high) | Blocked (very high) |
|---|---|---|---|---|
| The real customer, usual device | {_pct(ident['genuine'])} |
| Impostor who also has the customer's device | {_pct(ident['impostor_known_device'])} |
| Impostor on their own device | {_pct(ident['impostor_new_device'])} |

**How to read this.** An error rate around a quarter is normal for four timing features and
ten samples of one short password, and far too high to be a login method. That is why
CogniGuard never uses typing as a password replacement: it decides who gets an extra
question. The device and location signals carry most of the weight against a remote attacker,
which the last row shows. Published detectors reach roughly 10% on this dataset with all 31
raw timing features and 200 enrolment samples.

## 2. Is this a human at all?

The LSTM autoencoder models what human input looks like in general. ROC-AUC against
{ae['n']} human windows:

| Distorted input | ROC-AUC |
|---|---|
| Scripted typing (constant, 8 ms gaps) | {ae['bot']:.3f} |
| Heavily slowed input, as over a laggy remote-control session | {ae['remote']:.3f} |

Both distortions are simulated from the benchmark data; the project has no recordings of
real remote-access fraud. Some of the human windows come from people whose data also trained
the model, so read these as a sanity check, not a held-out result. The autoencoder does **not**
separate one person from another.

## 3. Is this payment fraudulent?

XGBoost on held-out payers of the synthetic dataset
({len(test):,} payments, {100 * test['label'].mean():.1f}% fraud):

| Features | ROC-AUC | PR-AUC |
|---|---|---|
| Transaction context + behaviour score | {full['roc_auc']:.3f} | {full['pr_auc']:.3f} |
| Transaction context only | {ablated['roc_auc']:.3f} | {ablated['pr_auc']:.3f} |

**These are synthetic data results.** The generator (`training/datasets/synthetic_txn.py`)
decides what fraud looks like, so high scores show that the pipeline learns what it is given
and that behaviour adds information to the second stage. They say nothing about performance
on real payments.
"""
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    return OUT


if __name__ == "__main__":
    main()
