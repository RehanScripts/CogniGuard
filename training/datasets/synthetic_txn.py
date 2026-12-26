"""Synthetic UPI transaction history generator.

No real customer data is used anywhere in this repository. This module simulates a
population of payers with their own spending habits, then injects three fraud patterns
that the platform is designed to catch:

* ``ato``   -- account takeover: unfamiliar behaviour, new payee, larger-than-usual amount
* ``app``   -- authorised push payment / coercion: *normal* behaviour, new payee, big amount
* ``burst`` -- mule fan-out: a short run of rapid payments to new payees

Every row carries a ``behavior_score`` (0 = looks like the owner, 1 = does not), so the
fraud model learns how to weigh behaviour against transaction context. Legitimate rows
deliberately include hard negatives (big one-off purchases, late-night payments, noisy
typing) and some fraud is deliberately subtle, so the classes overlap.

Regenerate the committed CSV with::

    python -m training.datasets.synthetic_txn
"""

from __future__ import annotations

import argparse
import os

import numpy as np
import pandas as pd

SEED = 1337
N_PAYERS = 300
START = pd.Timestamp("2026-01-01", tz="Asia/Kolkata")
DAYS = 60
FRAUD_PAYER_RATE = 0.40
DEFAULT_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "SAMPLE_DATA", "synthetic_transactions.csv")
)

# Hour-of-day weights for normal payments: busy daytime/evening, a thin overnight tail.
_HOUR_WEIGHTS = np.array(
    [2, 1, 1, 1, 1, 2, 6, 14, 24, 32, 36, 38, 40, 36, 32, 32, 34, 40, 48, 50, 44, 30, 14, 6], float
)
_HOUR_WEIGHTS /= _HOUR_WEIGHTS.sum()


def _timestamp(rng: np.random.Generator, day: int, hour: int) -> pd.Timestamp:
    return START + pd.Timedelta(
        days=int(day), hours=int(hour), minutes=int(rng.integers(60)), seconds=int(rng.integers(60))
    )


def generate(*, n_payers: int = N_PAYERS, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows: list[dict] = []

    for p in range(n_payers):
        payer = f"payer{p:04d}@demo"
        typical = float(np.exp(rng.normal(6.6, 0.7)))  # median spend around Rs 735
        contacts = [f"payee{rng.integers(0, 4000):05d}@demo" for _ in range(rng.integers(4, 14))]

        def add(ts, payee, amount, behavior, label=0, scenario="normal", *, _payer=payer):
            rows.append(
                {
                    "ts": ts,
                    "payer_id": _payer,
                    "payee_id": payee,
                    "amount": round(float(max(amount, 1.0)), 2),
                    "behavior_score": round(float(np.clip(behavior, 0.0, 1.0)), 4),
                    "label": label,
                    "scenario": scenario,
                }
            )

        for _ in range(int(rng.integers(20, 55))):
            day, hour = rng.integers(DAYS), rng.choice(24, p=_HOUR_WEIGHTS)
            new = rng.random() < 0.10
            payee = f"payee{rng.integers(0, 4000):05d}@demo" if new else rng.choice(contacts)
            amount = typical * float(np.exp(rng.normal(0, 0.6)))
            if rng.random() < 0.03:  # rent, fees, electronics: large but legitimate
                amount *= rng.uniform(5, 20)
            # A noisy minority of genuine sessions look unfamiliar (new keyboard, injury...).
            behavior = rng.beta(2, 8) if rng.random() > 0.05 else rng.beta(5, 4)
            add(_timestamp(rng, day, hour), payee, amount, behavior)

        if rng.random() < FRAUD_PAYER_RATE:
            scenario = rng.choice(["ato", "app", "burst"], p=[0.40, 0.42, 0.18])
            day = rng.integers(DAYS // 3, DAYS)
            hour = rng.integers(0, 6) if rng.random() < 0.4 else rng.integers(8, 23)
            first = _timestamp(rng, day, hour)
            if scenario == "ato":
                for i in range(int(rng.integers(1, 4))):
                    add(
                        first + pd.Timedelta(minutes=4 * i),
                        f"mule{rng.integers(0, 200):04d}@demo",
                        typical * rng.uniform(1.5, 15),
                        rng.beta(8, 2.5),
                        1,
                        scenario,
                    )
            elif scenario == "app":
                add(
                    first,
                    f"mule{rng.integers(0, 200):04d}@demo",
                    typical * rng.uniform(8, 60),
                    rng.beta(2.5, 6),
                    1,
                    scenario,
                )
            else:
                for i in range(int(rng.integers(4, 9))):
                    add(
                        first + pd.Timedelta(minutes=2 * i),
                        f"mule{rng.integers(0, 200):04d}@demo",
                        typical * rng.uniform(1, 6),
                        rng.beta(5, 4),
                        1,
                        scenario,
                    )

    df = pd.DataFrame(rows).sort_values(["ts", "payer_id"], kind="stable").reset_index(drop=True)
    df.insert(0, "transaction_id", [f"SYN{i:07d}" for i in range(len(df))])
    df["ts"] = df["ts"].map(lambda t: t.isoformat())
    return df


def main() -> str:
    parser = argparse.ArgumentParser(description="Generate the synthetic transaction dataset")
    parser.add_argument("--out", default=DEFAULT_PATH)
    args = parser.parse_args()
    df = generate()
    df.to_csv(args.out, index=False)
    print(f"wrote {len(df)} rows ({int(df['label'].sum())} fraud) to {args.out}")
    return args.out


if __name__ == "__main__":
    main()
