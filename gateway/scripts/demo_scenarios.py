#!/usr/bin/env python3
"""Runs the demo scenarios against a live gateway and checks each outcome.

    python gateway/scripts/demo_scenarios.py              # all scenarios
    python gateway/scripts/demo_scenarios.py --scenario hijack
    docker compose exec gateway python -m scripts.demo_scenarios

Standard library only. It behaves like a third-party client: it knows no secret and signs
telemetry with the one-time key that comes with each nonce. The gateway must run with
APP_ENV=dev (one-time codes are read from the dev-only endpoint). Exits 1 if any outcome
differs from what is documented.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import random
import sys
import time
import urllib.error
import urllib.request
import uuid

GENUINE, PASSWORD = "genuine", "Passw0rd!"
KNOWN_DEVICE = "known-mumbai-device-001"
ADMIN = {"email": "admin@cogniguard.dev", "password": "Passw0rd!"}
MUMBAI, TALLINN = "19.07,72.87", "59.43,24.75"

_rng = random.Random(7)
_base = "http://localhost:8000"
_failures: list[str] = []


# ------------------------------------------------------------------------------- client


def call(method: str, path: str, body: dict | None = None, *, token=None, geo=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if geo:
        headers["X-Demo-Geo"] = geo
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{_base}/api/v1{path}", data, headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def typing(hold: float, flight: float, jitter: float, n: int = 24) -> list[dict]:
    events, t = [], 0.0
    for _ in range(n):
        up = t + max(hold + _rng.uniform(-jitter, jitter) / 2, 20.0)
        events.append({"key": "x", "down": round(t, 3), "up": round(up, 3)})
        t = up + max(flight + _rng.uniform(-jitter, jitter), 10.0)
    return events


def genuine_typing() -> list[dict]:
    return typing(hold=80, flight=110, jitter=20)


def stranger_typing() -> list[dict]:
    return typing(hold=210, flight=430, jitter=260)


_seq = 0


def _next_seq() -> int:
    """Epoch milliseconds, never repeating: the same convention as the capture SDKs."""
    global _seq
    _seq = max(_seq + 1, time.time_ns() // 1_000_000)
    return _seq


def telemetry(device: str, keys: list[dict], action: str = "LOGIN") -> dict:
    issued = call("GET", "/auth/nonce")[1]
    metrics = {
        "channel": "web",
        "source": "web_sdk",
        "action": {"type": action},
        "keystroke": {"events": keys, "field_id": "username"},
        "mouse": None,
        "touch": None,
        "derived_features": None,
        "ae_recon_error": None,
        "ae_model_version": None,
        "context": {
            "submitted_at": "",
            "page": "demo",
            "pre_txn_dwell_ms": 0.0,
            "session_age_s": 0.0,
            "correction_rate": 0.0,
        },
    }
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    canonical = json.dumps(metrics, sort_keys=True, separators=(",", ":"))
    message = issued["nonce"] + canonical + device + ts
    signature = hmac.new(bytes.fromhex(issued["signing_key"]), message.encode(), hashlib.sha256)
    return {
        **metrics,
        "nonce": issued["nonce"],
        "seq": _next_seq(),
        "ts": ts,
        "integrity_sig": signature.hexdigest(),
        "device": {"fingerprint": device, "ua": "demo-runner", "platform": "web"},
    }


def login(user: str, device: str, keys: list[dict], *, geo: str | None = MUMBAI):
    body = {"username": user, "password": PASSWORD, "behavior": telemetry(device, keys)}
    return call("POST", "/auth/login", body, geo=geo)


def one_time_code(challenge_id: str) -> str:
    status, body = call("GET", f"/dev/otp/{challenge_id}")
    if status != 200:
        sys.exit("Cannot read the one-time code: run the gateway with APP_ENV=dev.")
    return body["otp"]


def session(user: str, device: str, keys: list[dict]) -> str:
    """Log in, answering a step-up challenge if there is one."""
    _, body = login(user, device, keys)
    if body["action"] == "verify":
        challenge = body["step_up"]["challenge_id"]
        answer = {"challenge_id": challenge, "otp_or_assertion": one_time_code(challenge)}
        _, body = call("POST", "/auth/step-up/verify", answer)
    if not body.get("session_token"):
        sys.exit(f"Could not log in as {user}: {json.dumps(body)[:300]}")
    return body["session_token"]


def codes(body: dict) -> set[str]:
    return {c["code"] for c in body.get("reason_codes", [])}


# ------------------------------------------------------------------------------- output


def show(body: dict) -> None:
    print(
        f"    -> {body.get('action')}  band={body.get('risk_band')}  "
        f"score={body.get('risk_score')}  behaviour={body.get('behavior_score_source')}"
    )
    if codes(body):
        print(f"       reasons: {', '.join(sorted(codes(body)))}")
    for amp in body.get("amplifiers") or []:
        print(f"       amplifier: {amp['code']} x{amp['multiplier']} ({amp['detail']})")


def check(what: str, ok: bool) -> None:
    print(f"    [{'PASS' if ok else 'FAIL'}] {what}")
    if not ok:
        _failures.append(what)


# ---------------------------------------------------------------------------- scenarios


def genuine() -> None:
    """Genuine customer: known device, usual city, usual rhythm"""
    status, body = login(GENUINE, KNOWN_DEVICE, genuine_typing())
    show(body)
    check("signs straight in", status == 200 and body["action"] == "allow")
    check("risk band is low", body["risk_band"] == "low")


def takeover() -> None:
    """Account takeover: right password, but a new device, a new country and a stranger's typing"""
    _, body = login(GENUINE, f"attacker-{uuid.uuid4()}", stranger_typing(), geo=TALLINN)
    show(body)
    check("no session without a step-up", body["action"] != "allow" and not body["session_token"])
    check("NEW_DEVICE and GEO_CHANGE are reported", {"NEW_DEVICE", "GEO_CHANGE"} <= codes(body))


def coercion() -> None:
    """APP fraud: the real customer is talked into sending Rs 50,000 to a 40-minute-old payee"""
    token = session(GENUINE, KNOWN_DEVICE, genuine_typing())
    behavior = telemetry(KNOWN_DEVICE, genuine_typing(), "TRANSFER")
    transfer = {
        "amount": 50000,
        "beneficiary_vpa": "scammer@upi",
        "transfer_type": "UPI",
        "channel": "web",
        "behavior": behavior,
    }
    _, body = call("POST", "/payment/score", transfer, token=token)
    show(body)
    controls = body.get("txn_controls") or {}
    check("not allowed outright", body["action"] != "allow")
    check("NEW_BENEF_HIGHVAL amplifier fired", "NEW_BENEF_HIGHVAL" in codes(body))
    check("cooling-off period set", bool(controls.get("cooling_until")))
    if body["action"] != "verify":
        return

    before = call("GET", "/banking/accounts", token=token)[1][0]["balance"]
    challenge = body["step_up"]["challenge_id"]
    answer = {"challenge_id": challenge, "otp_or_assertion": one_time_code(challenge)}
    call("POST", "/payment/step-up/verify", answer, token=token)
    latest = call("GET", "/banking/transactions?limit=1", token=token)[1][0]
    after = call("GET", "/banking/accounts", token=token)[1][0]["balance"]
    check("even with the right code the money is held", latest["status"] == "cooling")
    check("balance untouched during the hold", before == after)
    _, cancelled = call("POST", f"/payment/{latest['transaction_id']}/cancel", {}, token=token)
    check("the customer can still cancel", cancelled.get("status") == "cancelled")


def replay() -> None:
    """Replay: a captured, correctly signed login is sent a second time"""
    captured = telemetry(f"replay-{uuid.uuid4()}", genuine_typing())
    body = {"username": GENUINE, "password": PASSWORD, "behavior": captured}
    first, _ = call("POST", "/auth/login", body)
    second, rejected = call("POST", "/auth/login", body)
    show(rejected)
    check("first use is accepted", first == 200)
    check("second use is refused", second == 400 and "NONCE_INVALID" in codes(rejected))


def hijack() -> None:
    """Session hijack: someone else takes over the keyboard of a logged-in, enrolled customer"""
    user, device = f"demo-{uuid.uuid4().hex[:8]}", f"device-{uuid.uuid4()}"
    account = {"username": user, "password": PASSWORD}
    _, created = call("POST", "/auth/register", account)
    challenge = created["challenge_id"]
    confirm = {"challenge_id": challenge, "otp_code": one_time_code(challenge)}
    call("POST", "/auth/register/verify-email", confirm)
    call("POST", "/auth/consent", {**account, "action": "GRANT"})
    token = ""
    for _ in range(10):
        token = session(user, device, genuine_typing())
    print("    10 logins done, typing profile enrolled")

    _, mine = call("POST", "/behavior/ingest", telemetry(device, genuine_typing()), token=token)
    show(mine)
    check("the customer keeps working undisturbed", mine["action"] == "allow")
    _, theirs = call("POST", "/behavior/ingest", telemetry(device, stranger_typing()), token=token)
    show(theirs)
    check("the takeover is recognised", bool(theirs.get("reauth")))
    status, _ = call("GET", "/banking/accounts", token=token)
    check("the session is dead", status == 401)


def explain() -> None:
    """Analyst view: which features drove the latest payment score"""
    _, admin = call("POST", "/admin/login", ADMIN)
    token = admin["token"]
    _, events = call("GET", "/admin/events?limit=50", token=token)
    payment = next((e for e in events if e.get("entity_type") == "transaction"), None)
    if payment is None:
        print("    no payments scored yet; run the coercion scenario first")
        return
    status, body = call("POST", f"/admin/explain/{payment['score_id']}", {}, token=token)
    for f in body.get("top_features", [])[:5]:
        print(f"       {f['feature']:20s} {f['shap_value']:+.3f}")
    check("explanation returned", status == 200 and bool(body.get("top_features")))


SCENARIOS = {f.__name__: f for f in (genuine, takeover, coercion, explain, replay, hijack)}


def main() -> int:
    global _base
    parser = argparse.ArgumentParser(description="CogniGuard demo scenarios")
    parser.add_argument("--scenario", choices=[*SCENARIOS, "all"], default="all")
    parser.add_argument("--base", default=_base, help="gateway URL (default: %(default)s)")
    args = parser.parse_args()
    _base = args.base.rstrip("/")
    try:
        call("GET", "/auth/nonce")
    except urllib.error.URLError as e:
        print(f"No gateway at {_base} ({e.reason}). Start the stack first: docker compose up -d")
        return 1

    chosen = SCENARIOS.values() if args.scenario == "all" else [SCENARIOS[args.scenario]]
    for i, scenario in enumerate(chosen, 1):
        print(f"\n{i}. {scenario.__doc__}")
        scenario()
    print(f"\n{'All checks passed.' if not _failures else f'{len(_failures)} check(s) FAILED.'}")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
