# Architecture

## The path of one request

```mermaid
sequenceDiagram
    participant C as Client SDK
    participant G as Gateway
    participant R as Redis
    participant M as Models
    participant P as PostgreSQL
    participant K as Kafka
    C->>G: GET /auth/nonce
    G-->>C: nonce + signing key, both valid once
    C->>G: login / payment / session telemetry, signed
    G->>R: consume nonce, check sequence and signature
    G->>R: read online features and policy
    G->>M: behaviour score, identity match, fraud score
    G->>G: rules, policy, decision
    G-->>C: allow / verify / block, with reasons
    G--)P: score, decision, audit row
    G--)K: events for the feature engine and the SOC feed
```

Events are published **after** the decision and carry its outcome. A refused login therefore
never makes the attacker's device "known", and risky sessions never shift a customer's baseline.

## Components

| Part | Job | Code |
|---|---|---|
| Capture SDKs | Record timing, strip password characters, sign | `behavior-sdk/`, `android/capture-sdk/` |
| Integrity | One-time nonce, HMAC, sequence, clock skew | `services/integrity.py` |
| Feature reader | Redis features + this request → model input | `services/feature_reader.py` |
| Scoring stack | Routes between models, combines, applies rules | `scoring/stack.py` |
| Policy and decision | Score × stakes → action, factors, holds | `services/policy.py`, `services/decision_engine.py` |
| Flows | Login, payment, continuous re-scoring | `services/{auth,payment,behavior}_flow.py` |
| Settlement | Ledger moves, holds, cancellation | `services/settlement.py`, `jobs/settle.py` |
| Feature engine | Events → running features in Redis | `flink-jobs/sinks.py` |
| Governance | Registry, champion/challenger, drift | `scoring/registry.py`, `scoring/shadow.py`, `training/` |

Paths without a folder are under `gateway/app/`.

## Scoring

| Signal | Model | Used when |
|---|---|---|
| Is this human input? | LSTM autoencoder: ONNX in the gateway, TFLite on Android | A session has at least four typed samples, or the phone sent its own result |
| Is this ordinary input? | Isolation Forest, relative to the user's running baseline | Before that, and as fallback |
| Is this *this* customer? | Robust distance from the profile built from ten verified logins | Once enrolled |
| Can we trust the device? | Rule score: known, rooted, emulator, VPN, bound key | Always |
| Is this payment fraud? | XGBoost on payment features + behaviour score | Payments |

Nine behaviour features are shared by every model and client: typing speed, key latency, rhythm
variation, hold time, swipe velocity, swipe angle, touch pressure, acceleration variance and
pointer speed. A feature whose input was not used counts as *not measured*, not as zero.

**Payment rules** multiply the score. The multipliers live in the policy.

| Rule | Fires when | × |
|---|---|---|
| `NEW_BENEF_HIGHVAL` | Payee added under two hours ago, amount over 80% of the usual (or over ₹5,000 with no history) | 1.5 |
| `AMOUNT_SPIKE` | Amount over three times the usual | 1.4 |
| `RAPID_FANOUT` | Three or more new payees in a short time | 1.4 |
| `DRAIN` | At least 90% of the balance goes to a new payee | 1.3 |
| `COERCION_TIME` | Between midnight and 6 am, after a pause of 30 seconds or more | 1.2 |

**When something is missing**, the gateway asks instead of guessing: without a fraud model it falls
back to rules, marks the decision `degraded_mode`, and never answers with a silent `allow`.

## Design rules

1. Scoring reads features from Redis, never from PostgreSQL.
2. Telemetry is untrusted until its one-time signature is checked; the server derives the key, so
   no long-lived secret ships in a client.
3. Unknown is not guilty: a new customer can be challenged, not blocked for being new.
4. Only verified, low-risk behaviour teaches a profile.
5. Thresholds, weights and multipliers live in the policy, which an admin can change at runtime.
6. Every decision is stored with its reasons, model version and latency.
7. A second factor is enforced by the server. The client is only told which one to show.

## Data

**Redis** holds what a decision needs within milliseconds: profile and spending statistics
(`user:{id}:profile`), velocity windows, known devices, payees and places, behaviour baselines
(`behavior:{id}:*`), session risk, nonces, challenges, throttles and the active policy.

**PostgreSQL** holds the record: customers, devices, sessions, accounts, transactions, scores,
decisions, cases, audit log, model registry.

**S3 / MinIO** holds training partitions, model artifacts and feature snapshots.

**Kafka** topics: `behavior_events`, `device_events`, `login_events`, `transaction_events` feed the
feature engine; `risk_scores` and `decisions` feed the SOC dashboard.

## Consent

Behaviour is stored only with consent. Withdrawing it removes the samples, the profile and the
Redis keys in the same request; audit rows stay, without behaviour data. `jobs/rtbf.py` repeats the
purge for anything that was missed.

## Two ways to run the feature engine

`docker-compose.yml` runs `feature_engine.py` on a Flink cluster. `docker-compose.lite.yml` runs
`local_runner.py`, a plain Kafka consumer. Both call the same functions in `sinks.py`, so features
come out the same; only throughput and fault tolerance differ.
