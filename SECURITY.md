# Security

CogniGuard is a hackathon prototype. It has not been audited and must not be used with real
accounts or real customer data.

## Report a vulnerability

Please do not open a public issue. Use **Security → Report a vulnerability** on GitHub, or contact
the owner through their GitHub profile. Describe the steps to reproduce and the impact.

## What is implemented

| Concern | Measure |
|---|---|
| Passwords | Argon2id |
| Sessions | Short-lived JWTs, revocable at once |
| Forged or replayed telemetry | HMAC with a key that is valid for one nonce, consumed atomically; growing sequence; clock check |
| Secrets in clients | None. The gateway will not start outside `dev` and `test` with default secrets |
| Guessing | Throttling per address and device, never by locking the account; five tries per one-time code |
| Second factor | Enforced by the server; on Android a signature from a Keystore key |
| Staff access | Separate tokens and roles, including for the live feed |
| Payments | Positive amounts only, balance checked under a row lock, holds enforced by the server |
| Privacy | Consent before storing behaviour; withdrawal deletes it at once |
| Local ports | Databases listen on `127.0.0.1` only |

## Known limits

- A browser fingerprint is a hint, not proof of a device.
- `APP_ENV=dev` accepts a fixed one-time code and a simulated location. Never expose it.
- No TLS, secret manager, rate-limiting proxy or backups are included.
