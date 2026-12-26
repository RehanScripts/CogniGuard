# API

Base URL `http://localhost:8000/api/v1`. Every field is described in the interactive docs at
http://localhost:8000/docs; this page explains how the pieces fit.

Send tokens as `Authorization: Bearer <token>`. **C** = customer token, **S** = staff token,
**A** = admin only.

## Signed telemetry

Login, payments and session updates carry a `behavior` payload that proves it was made now, once.

1. `GET /auth/nonce` returns `nonce`, `signing_key` and `expires_at`.
2. Build the payload: `channel`, `source`, `device`, `action`, `keystroke`, `mouse`, `touch`, …
3. `integrity_sig = HMAC_SHA256(signing_key, nonce + canonical(metrics) + device.fingerprint + ts)`,
   where `canonical` is JSON with sorted keys and no spaces.

`seq` must grow with every request from a device. The SDKs do all this; `telemetry()` in
[`demo_scenarios.py`](../gateway/scripts/demo_scenarios.py) is a 30-line example.

| Rejection | Status | Cause |
|---|---|---|
| `NONCE_INVALID` | 400 (409 on `/behavior/ingest`) | Used before, expired, or never issued |
| `SEQ_REPLAY` | same | Sequence number not higher than the last one |
| `HMAC_MISMATCH`, `TIMESTAMP_SKEW` | 400 | Changed payload, or a clock that is far off |

## Decisions

Login and payment answer with the same shape:

```json
{
  "action": "verify",
  "risk_score": 47.2,
  "risk_band": "medium",
  "reason_codes": [{"code": "NEW_DEVICE", "detail": "…"}],
  "step_up": {"challenge_id": "…", "challenge_type": "OTP", "second_factor": null},
  "txn_controls": {"cooling_until": "…", "coercion_check": true},
  "session_token": null
}
```

`allow` comes with a `session_token` at login. `verify` comes with a `step_up` challenge to
answer. `txn_controls` appears on payments. `block` ends the attempt.

## Customer

| | Endpoint | Purpose |
|---|---|---|
| | `POST /auth/register`, `POST /auth/register/verify-email` | Open an account and confirm it with a code |
| | `POST /auth/login` | Password + telemetry → decision |
| | `POST /auth/step-up/verify` | Answer a login challenge: a code, or a signed assertion from a bound phone |
| | `POST /auth/otp/resend` | New code for the same challenge |
| C | `POST /auth/logout` | Revoke the token |
| C | `POST /auth/consent` | `GRANT` or `WITHDRAW`; without a token, the password is required |
| C | `POST /behavior/ingest` | Re-score the running session; `reauth: true` means it was ended |
| C | `POST /payment/score` | Score and, if allowed, make a payment |
| C | `POST /payment/step-up/verify` | Answer a payment challenge |
| C | `POST /payment/{transaction_id}/cancel` | Take back a payment that is on hold |
| C | `GET /risk/session/{session_id}` | Risk of one's own session |
| C | `GET /banking/{profile,accounts,transactions,beneficiaries,security-settings,login-history}` | Account data |
| C | `POST /banking/devices/{id}/trust`, `DELETE /banking/sessions/{id}` | Manage devices and sessions |
| C | `POST /enroll/` | Add an on-device sample to one's own profile |
| C | `GET /mobile/ae-model`, `GET /mobile/ae-calib/{user_id}` | Autoencoder and calibration for the app |
| C | `GET /mobile/device/enroll-challenge`, `POST /mobile/device/bind-biometric` | Bind a Keystore key |

Payments end in one of the states `allowed`, `cooling` (held), `pending` (waiting for a challenge),
`blocked`, `cancelled` or `failed`. Paying more than the balance returns `422 INSUFFICIENT_FUNDS`.

## Staff

| | Endpoint | Purpose |
|---|---|---|
| | `POST /admin/login` | Staff token |
| S | `GET /admin/events`, `/admin/users/{id}`, `/admin/users/{id}/auth-timeline`, `/admin/devices/{id}` | Investigate |
| S | `POST /admin/explain/{score_id}` | SHAP values, plus a written summary if `GROQ_API_KEY` is set |
| S | `GET /admin/cases`, `PATCH /admin/cases/{id}`, `POST /admin/cases/{id}/investigate` | Work on cases |
| S | `GET /admin/policy`, `GET /admin/models`, `GET /admin/drift` | Read the configuration and health |
| A | `PUT /admin/policy` | Change it; takes effect on the next decision |
| A | `POST /admin/models/{name}/promote`, `/rollback` | Switch the production model |
| A | `POST /admin/factory-reset` | Delete all customers; `APP_ENV=dev` or `test` only |

**Live feed:** open `ws://localhost:8000/ws/soc-feed` and send the staff token as the first message.
Anything else closes the socket with code 4401.

`GET /health` (outside `/api/v1`) reports each dependency.
