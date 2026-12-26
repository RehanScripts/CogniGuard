<p align="center">
  <img src="docs/assets/icon.png" alt="CogniGuard: securing every transaction after login, not just at the door" width="440" />
</p>

<p align="center"><b>Risk scoring for online banking that keeps checking after you log in.</b></p>

<p align="center">
  <a href="https://github.com/RehanScripts/CogniGuard/actions/workflows/ci.yml"><img src="https://github.com/RehanScripts/CogniGuard/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT" />
  <img src="https://img.shields.io/badge/python-3.11+-blue.svg" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/TypeScript-strict-blue.svg" alt="TypeScript strict" />
</p>

<p align="center">
  <a href="#the-problem">Problem</a> ·
  <a href="#how-a-decision-is-made">How it works</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#see-it-catch-something">Demo</a> ·
  <a href="#measured-results">Results</a> ·
  <a href="#what-this-is-not">Limits</a>
</p>

![A ₹45,000 transfer to a new payee is questioned before it leaves the account](docs/assets/web-coercion-check.png)

CogniGuard watches *how* someone uses a banking app (typing rhythm, pointer movement, device,
location, payment context) and turns that into a 0–100 risk score at login, during the
session and at every payment. Familiar behaviour passes without friction. Unfamiliar
behaviour gets a one-time code, a stronger check, a hold on the money, or a block.

It was built for a Central Bank of India hackathon. The bank in the demo, **CogniBank**, is
fictional.

## The problem

A password and an OTP prove who logged in. They say nothing about what happens next.

| Attack | Why a login check misses it | What CogniGuard does |
|---|---|---|
| **Account takeover** with a stolen password | The credentials are correct | Notices the new device, the impossible location and the unfamiliar typing |
| **Session hijack** by remote-access malware | Login already succeeded | Re-scores while the session runs, ends it when the typing changes hands |
| **Coerced transfer** ("digital arrest" scams) | It really is the customer | Looks at the payment, not the person: new payee, large amount, drained balance. Asks, then holds the money |

## How a decision is made

```mermaid
flowchart LR
    subgraph Clients
        W[Web app<br/>behavior-sdk]
        A[Android app<br/>capture-sdk + TFLite]
    end
    subgraph Gateway[FastAPI gateway]
        I[Integrity<br/>one-time nonce + HMAC] --> F[Feature reader]
        F --> S[Scoring stack] --> D[Policy<br/>allow / verify / block]
    end
    W & A --> I
    D --> R[(Redis<br/>online features)]
    R --> F
    D -- events --> K[[Kafka]] --> E[Flink feature engine] --> R
    D --> P[(PostgreSQL<br/>decisions, audit, ledger)]
    K --> SOC[SOC dashboard]
    M[(S3 / MinIO<br/>models, data lake)] --> S
```

1. **Capture.** The SDK records key-down and key-up *times*, never which password characters
   were typed. Each payload is signed with a key that is valid once.
2. **Score behaviour.** Three independent questions: does this look human at all (LSTM
   autoencoder, once a session has enough typing), is it normal compared with everyone
   (Isolation Forest), and is it *this* customer (distance from their own enrolled profile).
3. **Score the payment.** XGBoost combines the behaviour score with amount, payee, velocity and
   time of day. Rules then multiply the score for patterns such as a new payee with a large
   amount.
4. **Decide.** An editable policy maps the score and the stakes to an action:

| Score | Band | Login | Large payment |
|---|---|---|---|
| 0–30 | low | straight in | code, and held for 30 minutes |
| 30–60 | medium | one-time code | strong check, reconfirm, held |
| 60–85 | high | strong check | blocked |
| 85–100 | very high | blocked, case opened | blocked, case opened |

New customers are never blocked just for being unknown: until ten verified logins have built a
profile, uncertainty leads to a question, not a refusal.

| Analyst view: live feed | Why was this scored that way? |
|---|---|
| ![Live feed of scored logins, sessions and payments](docs/assets/soc-live-feed.png) | ![SHAP values for one payment](docs/assets/soc-explain.png) |

## Run it

You need Docker with Compose v2.24 or newer. No API keys are required.

```bash
git clone https://github.com/RehanScripts/CogniGuard.git
cd CogniGuard
cp .env.example .env
docker compose -f docker-compose.lite.yml up --build -d   # roughly 4 GB of RAM
```

The first start builds the images, creates the database, trains the small models and seeds the
demo accounts. `make health` reports `"status": "ok"` when it is ready.

| | URL | Sign in with |
|---|---|---|
| CogniBank web app | http://localhost:5173 | `genuine` / `Passw0rd!`, or create an account |
| SOC dashboard | http://localhost:5174 | `admin@cogniguard.dev` / `Passw0rd!` |
| API docs | http://localhost:8000/docs | |

The one-time code is always `123456` until you configure an email server in `.env`.

The lite setup replaces the Flink cluster with one small Python process that applies the same
feature updates. For the full streaming stack (roughly 8 GB of RAM):

```bash
docker compose --profile ui up --build -d     # adds Flink, UI on http://localhost:8081
```

The Android app is optional: [docs/android-setup.md](docs/android-setup.md).

## See it catch something

```bash
make demo        # or: python3 gateway/scripts/demo_scenarios.py
```

It plays six scenes against the running stack, using only the public API, and checks each
outcome:

| Scene | Outcome |
|---|---|
| The customer logs in as usual | allowed, low risk |
| A stranger uses the right password from Tallinn on a new device | challenged or blocked, with reasons |
| The customer is talked into sending ₹50,000 to a new payee | questioned, then held; cancelling returns control |
| An analyst asks why | SHAP values for that payment |
| A recorded request is sent again | rejected, `NONCE_INVALID` |
| Someone else starts typing in a logged-in session | session ended, case opened |

To try it by hand, create an account, log in ten times so that it learns you, then ask
someone else to type your password. More in [docs/demo-scenarios.md](docs/demo-scenarios.md).

## Measured results

Full method and caveats: [docs/model-evaluation.md](docs/model-evaluation.md), generated by
`python -m training.evaluate`.

| Question | Data | Result |
|---|---|---|
| Is it the same person typing? | CMU keystroke benchmark, 51 people | equal error rate 25.4%, ROC-AUC 0.81 |
| Impostor with the correct password, own device | same | 0% get in unchallenged, 45% blocked outright |
| Genuine customer, usual device | same | 58% no friction, 3% wrongly blocked |
| Is this payment fraud? | **synthetic** payments | ROC-AUC 0.999, PR-AUC 0.97 |
| Decision time, p95 | one client, 2 CPU cores | login 165 ms (budget 300), payment 39 ms (budget 500) |

A 25% error rate is ordinary for ten samples of one short password, and useless as a password
replacement. That is why typing only decides who gets asked an extra question. The payment
numbers show that the pipeline works, not that it would catch real fraud: the generator that
made the data also decided what fraud looks like.

## What is in the repository

```
gateway/          FastAPI service: auth, integrity, scoring, policy, payments, tests
flink-jobs/       Feature engine: PyFlink job and the lite runner share the same logic
training/         Datasets, model training, evaluation, drift, promotion
behavior-sdk/     TypeScript capture SDK
web-app/          CogniBank internet banking (React)
bank-dashboard/   SOC dashboard: live feed, cases, policy, model governance (React)
android/          Kotlin app and capture SDK with on-device inference
models/           Trained autoencoder; the other models train on first start
docs/             Architecture, API, evaluation, demo guide
```

## Tests

```bash
make test            # gateway and feature engine, inside the running stack
make test-frontend   # SDK, web app, dashboard
make lint
```

CI runs the gateway against real PostgreSQL and Redis with in-process stand-ins for Kafka and
S3, replays the demo scenes against a live server, and fails if a service is missing instead
of skipping the tests that need it.

## What this is not

- **Not production software.** It is a hackathon prototype that has had no security audit.
- **Not validated on real fraud.** No real payment or remote-access data was used.
- **The bank is a simulation.** Balances move in a local ledger; there is no UPI connection.
- **The web app cannot prove a device.** A browser fingerprint can be copied. On Android a
  hardware-backed key signs the strong check.
- **Behavioural data is personal data.** Capture needs consent, and withdrawing it deletes the
  profile and samples at once, but a real deployment needs its own legal review under the
  DPDP Act.

## Documentation

[Architecture](docs/architecture.md) ·
[API](docs/api-reference.md) ·
[Demo guide](docs/demo-scenarios.md) ·
[Model evaluation](docs/model-evaluation.md) ·
[Test accounts](docs/test-credentials.md) ·
[Android](docs/android-setup.md) ·
[Contributing](CONTRIBUTING.md) ·
[Security](SECURITY.md)

## Acknowledgements

CogniGuard started as a team hackathon project; the shared repository was
[xemorph64/Cogni_Guard](https://github.com/xemorph64/Cogni_Guard).

Data:

- Typing: [CMU Keystroke Dynamics Benchmark](https://www.cs.cmu.edu/~keystroke/), K. Killourhy and
  R. Maxion, "Comparing Anomaly Detectors for Keystroke Dynamics", DSN 2009.
- Touch and motion: the shipped autoencoder was trained with session features from
  [HMOG](https://hmog-dataset.github.io/hmog/) (Q. Yang et al., SenSys 2014; Z. Sitová et al., IEEE TIFS
  2016). HMOG may not be redistributed, so this repository carries a
  [synthetic stand-in](training/datasets/synthetic_touch.py). The College of William and Mary is
  not responsible for any analysis or interpretation here.
- Payments: generated by [`synthetic_txn.py`](training/datasets/synthetic_txn.py). No customer
  data is included.

Released under the [MIT License](LICENSE).
