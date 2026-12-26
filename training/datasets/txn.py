"""Adapter for ``synthetic_transactions.csv`` (see ``synthetic_txn.py``).

Turns the raw log into the exact feature columns the gateway computes online. Every
feature is causal: it only looks at the payer's transactions strictly before ``ts``, and
the ``odd_time`` / new-payee constants are imported from the gateway's feature reader so
training and serving cannot drift apart.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.feature_reader import (
    MAX_ABS_ZSCORE,
    MIN_AMOUNT_HISTORY,
    NEW_PAYEE_RISK,
    ODD_TIME_HOURS,
    amount_zscore,
)


def load(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    # Offsets are kept: ts.hour below must be the payer's local hour, as it is online.
    df["ts"] = pd.to_datetime(df["ts"])
    return df


def feature_frame(df: pd.DataFrame) -> pd.DataFrame:
    """One row per transaction, in the online feature space plus the fraud label."""
    hour_ns, day_ns = 3600 * 10**9, 24 * 3600 * 10**9
    rows = []
    for payer, g in df.sort_values("ts").groupby("payer_id", sort=True):
        ts_ns = g["ts"].dt.tz_convert("UTC").dt.as_unit("ns").astype("int64").to_numpy()
        hours = g["ts"].dt.hour.to_numpy()
        amounts = g["amount"].to_numpy(float)
        payees = g["payee_id"].tolist()
        behavior = g["behavior_score"].to_numpy(float)
        labels = g["label"].to_numpy(int)
        ids = g["transaction_id"].tolist()

        seen: set[str] = set()
        cumulative = np.concatenate([[0.0], np.cumsum(amounts)])
        for i in range(len(g)):
            prior = amounts[:i]
            enough = i >= MIN_AMOUNT_HISTORY
            mean = float(prior.mean()) if enough else 0.0
            std = float(prior.std()) if enough else 0.0
            from_1h = int(np.searchsorted(ts_ns, ts_ns[i] - hour_ns, side="right"))
            from_24h = int(np.searchsorted(ts_ns, ts_ns[i] - day_ns, side="right"))
            is_new_payee = payees[i] not in seen
            rows.append(
                {
                    "payer_id": payer,
                    "transaction_id": ids[i],
                    "amount": amounts[i],
                    "amount_zscore": amount_zscore(amounts[i], mean, std),
                    "velocity_1h": max(i - from_1h, 0),
                    "velocity_24h": max(i - from_24h, 0),
                    "amount_sum_24h": float(cumulative[i] - cumulative[min(from_24h, i)]),
                    "is_new_payee": is_new_payee,
                    "beneficiary_risk": NEW_PAYEE_RISK if is_new_payee else 0.0,
                    "odd_time": bool(hours[i] in ODD_TIME_HOURS),
                    "behavior_score": behavior[i],
                    "label": int(labels[i]),
                }
            )
            seen.add(payees[i])
    out = pd.DataFrame(rows)
    assert out["amount_zscore"].abs().max() <= MAX_ABS_ZSCORE
    return out
