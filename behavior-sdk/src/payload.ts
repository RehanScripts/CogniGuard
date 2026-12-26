import type { BehaviorPayload } from "./types.js";

export type UnsignedPayload = Omit<BehaviorPayload, "nonce" | "seq" | "ts" | "integrity_sig">;

/**
 * Marks a leaf as a Pydantic `float`-typed field. `gateway/app/services/integrity.py`'s
 * `canonical_metrics()` re-serializes the parsed `BehaviorPayload` model via
 * `model_dump(mode="json")`, and Pydantic coerces float-annotated fields (keystroke
 * down/up, the three context timing fields, every `derived_features` value,
 * `ae_recon_error`) to Python `float` regardless of what the wire JSON looked like —
 * so a whole-number value like
 * `12` round-trips through Python's `json.dumps` as `"12.0"`, not `"12"`. Untyped dict
 * passthrough fields (`mouse`, `touch`) get no such coercion, so their numbers are left
 * as plain JS numbers here, matching Python's literal pass-through.
 */
const PYFLOAT = Symbol("pyfloat");

interface PyFloat {
  [PYFLOAT]: true;
  v: number;
}

export function pyFloat(v: number): PyFloat {
  return { [PYFLOAT]: true, v };
}

function isPyFloat(x: unknown): x is PyFloat {
  return typeof x === "object" && x !== null && PYFLOAT in x;
}

/** Python's `repr(float)` for the same double. Both languages print the shortest digits
 * that round-trip, but Python switches to exponent notation below 1e-4 (and pads it to two
 * digits) where JavaScript waits until 1e-7. A slow 0.00005 px/ms swipe is enough to hit
 * the difference and make the gateway reject an honest signature. */
export function formatPyFloat(n: number): string {
  const abs = Math.abs(n);
  if (abs !== 0 && (abs < 1e-4 || abs >= 1e16)) {
    const [mantissa, exponent] = n.toExponential().split("e") as [string, string];
    return `${mantissa}e${exponent[0]}${exponent.slice(1).padStart(2, "0")}`;
  }
  return Number.isInteger(n) ? `${n}.0` : `${n}`;
}

/**
 * Recursively sorts object keys and serializes with no whitespace — must byte-for-byte
 * match Python's `json.dumps(metrics, sort_keys=True, separators=(",", ":"))`.
 *
 * The sort is unconditional and depth-independent: every object encountered at every
 * level of the tree (top-level metrics, nested blocks, objects inside arrays) is
 * re-sorted by key here, exactly as `sort_keys=True` re-sorts every dict Python's
 * encoder visits, at any depth. Neither side ever relies on caller-supplied insertion
 * order — that's what makes the two implementations agree byte-for-byte regardless of
 * the order fields were assigned when the payload was built. Never replace this with
 * an "only sort the top level" shortcut.
 */
export function canonical(value: unknown): string {
  if (value === null || value === undefined) return "null";
  if (isPyFloat(value)) return formatPyFloat(value.v);
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (typeof value === "object") {
    const obj = value as Record<string, unknown>;
    const keys = Object.keys(obj).sort();
    return `{${keys.map((k) => `${JSON.stringify(k)}:${canonical(obj[k])}`).join(",")}}`;
  }
  if (typeof value === "number" && !Number.isInteger(value)) return formatPyFloat(value);
  return JSON.stringify(value);
}

function buildCanonicalMetricsTree(p: UnsignedPayload): unknown {
  return {
    channel: p.channel,
    source: p.source,
    action: { type: p.action.type },
    keystroke: p.keystroke
      ? {
          events: p.keystroke.events.map((e) => ({ key: e.key, down: pyFloat(e.down), up: pyFloat(e.up) })),
          field_id: p.keystroke.field_id,
        }
      : null,
    mouse: p.mouse
      ? {
          moves: p.mouse.moves.map((m) => ({ x: m.x, y: m.y, t: m.t })),
          clicks: p.mouse.clicks.map((c) => ({ t: c.t, dur: c.dur })),
        }
      : null,
    touch: p.touch ? { swipes: p.touch.swipes.map((s) => ({ len: s.len, dur: s.dur, vx: s.vx, vy: s.vy })) } : null,
    derived_features: p.derived_features
      ? Object.fromEntries(Object.entries(p.derived_features).map(([k, v]) => [k, pyFloat(v)]))
      : null,
    ae_recon_error: p.ae_recon_error === null ? null : pyFloat(p.ae_recon_error),
    ae_model_version: p.ae_model_version,
    context: {
      submitted_at: p.context.submitted_at,
      page: p.context.page,
      pre_txn_dwell_ms: pyFloat(p.context.pre_txn_dwell_ms),
      session_age_s: pyFloat(p.context.session_age_s),
      correction_rate: pyFloat(p.context.correction_rate),
    },
  };
}

function toHex(buf: ArrayBuffer): string {
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function fromHex(hex: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(hex.match(/../g) ?? [], (byte) => parseInt(byte, 16));
}

/** `msg = nonce‖canonical(metrics)‖fingerprint‖ts`, keyed with the one-time `signing_key`
 * the gateway handed out together with the nonce (gateway/app/services/integrity.py). */
async function hmacSha256Hex(signingKeyHex: string, msg: string): Promise<string> {
  const hmacKey = await crypto.subtle.importKey(
    "raw",
    fromHex(signingKeyHex),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return toHex(await crypto.subtle.sign("HMAC", hmacKey, new TextEncoder().encode(msg)));
}

// Seeded from wall-clock epoch millis, not 0: the gateway's per-binding seq floor
// (`seq:{device_fp}` in integrity.py) is monotonic and persists across login cycles, so a
// client that restarts seq at 0/1 on every fresh page-load/login collides with that stored
// floor and trips SEQ_REPLAY on the second login from the same device. An epoch-millis base
// is strictly increasing across reloads and matches the gateway's own seq convention.
let seqCounter = Date.now();

/** Re-seeds the monotonic seq counter for a fresh login/session (a fresh nonce cycle).
 * Uses `max(current, now)` so seq is never moved backward — the server floor only ever
 * advances, so the client must too. */
export function resetSequence(): void {
  seqCounter = Math.max(seqCounter, Date.now());
}

export interface IssuedNonce {
  nonce: string;
  /** Hex HMAC key, valid for this nonce only. */
  signingKey: string;
  expiresAt: string;
}

export async function fetchNonce(apiBase: string): Promise<IssuedNonce> {
  const res = await fetch(`${apiBase}/api/v1/auth/nonce`);
  if (!res.ok) {
    throw new Error(`fetchNonce failed: ${res.status} ${res.statusText}`);
  }
  const body = (await res.json()) as { nonce: string; signing_key: string; expires_at: string };
  return { nonce: body.nonce, signingKey: body.signing_key, expiresAt: body.expires_at };
}

export async function signPayload(
  partial: UnsignedPayload,
  nonce: string,
  signingKey: string,
): Promise<BehaviorPayload> {
  const ts = new Date().toISOString();
  const seq = ++seqCounter;
  const canonicalStr = canonical(buildCanonicalMetricsTree(partial));
  const msg = nonce + canonicalStr + partial.device.fingerprint + ts;
  const integrity_sig = await hmacSha256Hex(signingKey, msg);
  return { ...partial, nonce, seq, ts, integrity_sig };
}
