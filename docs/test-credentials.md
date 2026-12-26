# Test accounts

Seeded automatically on start. They exist only in the local demo.

| Where | Sign in | Password | Can do |
|---|---|---|---|
| Web app, Android app | `genuine` | `Passw0rd!` | Customer with a spending history and a known Mumbai device |
| SOC dashboard | `admin@cogniguard.dev` | `Passw0rd!` | Everything, including policy, model promotion and rollback |
| SOC dashboard | `analyst@cogniguard.dev` | `Passw0rd!` | Read everything, work on cases |

`genuine` has no typing profile of its own yet. In a browser it is also a new device, so the
first login asks for a code.

**One-time code: `123456`.** This is the `DEV_OTP` setting, honoured only with `APP_ENV=dev`. Remove
it from `.env` to get random codes, and set the `SMTP_*` values to have them emailed.

## Tokens for the API

```bash
curl -s localhost:8000/api/v1/admin/login -H 'content-type: application/json' \
  -d '{"email":"admin@cogniguard.dev","password":"Passw0rd!"}'          # → "token"
```

Customer login needs signed typing telemetry, so use the web app, or copy the few lines of
`telemetry()` in [`demo_scenarios.py`](../gateway/scripts/demo_scenarios.py). It returns
`session_token`. Send either one as `Authorization: Bearer <token>`.

## Infrastructure

Bound to `127.0.0.1`, so other machines on your network cannot reach them.

| Service | Address | User | Password |
|---|---|---|---|
| MinIO console | http://localhost:9001 | `minioadmin` | `minioadmin` |
| PostgreSQL | `localhost:5432/cogniguard` | `cogniguard` | `cogniguard_dev_pw` |
| Redis | `localhost:6379` | none | none |
