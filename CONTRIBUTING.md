# Contributing

## Set up

```bash
git clone https://github.com/RehanScripts/CogniGuard.git
cd CogniGuard
cp .env.example .env
make up-lite
make health
```

The gateway reloads when you edit `gateway/`; so do both web apps.

## Before you open a pull request

```bash
make test            # gateway and feature engine
make test-frontend   # SDK, web app, dashboard
make demo            # the promises in the README
make lint            # needs: pip install ruff==0.17.8 black==26.12.0
```

Branch from `main` as `feat/<name>` or `fix/<name>`, and write commits as
`type(scope): summary`, for example `fix(gateway): keep idle sessions alive`.

## Rules of the house

- Scoring never reads features from PostgreSQL.
- Thresholds, weights and multipliers belong in the policy, not in code.
- A change to what clients sign must update all three implementations and the shared golden
  vector (`golden_canonical_mobile.json`).
- Never commit customer data, real or real-looking. Generate it.
- Changed a scorer? Run `python -m training.evaluate` and commit the new `docs/model-evaluation.md`.
- Routers stay thin; logic lives in `services/` and `scoring/`. In TypeScript, all API calls go
  through `api.ts`.

Report security problems as described in [SECURITY.md](SECURITY.md), not in an issue.
