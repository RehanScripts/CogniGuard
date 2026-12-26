"""Release transfers whose cooling-off period has ended. Run as ``python -m app.jobs.settle``
(cron / Kubernetes CronJob in a real deployment)."""

from __future__ import annotations

from ..db import SessionLocal
from ..services.settlement import release_due

if __name__ == "__main__":
    with SessionLocal() as session:
        print({"released": release_due(session)})
