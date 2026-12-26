import { type ClipboardEvent, type FormEvent, useEffect, useRef, useState } from "react";

import { resendCode } from "../api";

const LENGTH = 6;
const RESEND_AFTER_S = 30;
// Set only for local demos that run without an email server (see .env.example).
const DEMO_CODE = import.meta.env.VITE_DEMO_OTP as string | undefined;

interface OneTimeCodeProps {
  challengeId: string;
  busy: boolean;
  error: string | null;
  onSubmit: (code: string) => void;
}

/** Six-box code entry with paste support and a working resend. */
export default function OneTimeCode({ challengeId, busy, error, onSubmit }: OneTimeCodeProps) {
  const [digits, setDigits] = useState<string[]>(Array(LENGTH).fill(""));
  const [wait, setWait] = useState(RESEND_AFTER_S);
  const [notice, setNotice] = useState<string | null>(null);
  const boxes = useRef<(HTMLInputElement | null)[]>([]);

  useEffect(() => {
    if (wait <= 0) return;
    const timer = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(timer);
  }, [wait]);

  function type(index: number, value: string) {
    const digit = value.replace(/\D/g, "").slice(-1);
    setDigits((prev) => prev.map((d, i) => (i === index ? digit : d)));
    if (digit) boxes.current[index + 1]?.focus();
  }

  function paste(e: ClipboardEvent) {
    const pasted = e.clipboardData.getData("text").replace(/\D/g, "").slice(0, LENGTH);
    if (!pasted) return;
    e.preventDefault();
    setDigits(Array.from({ length: LENGTH }, (_, i) => pasted[i] ?? ""));
    boxes.current[Math.min(pasted.length, LENGTH - 1)]?.focus();
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const code = digits.join("");
    if (code.length === LENGTH) onSubmit(code);
  }

  async function resend() {
    setWait(RESEND_AFTER_S);
    const { status } = await resendCode(challengeId);
    setNotice(
      status === 200
        ? "A new code is on its way."
        : status === 429
          ? "You have asked for too many codes. Please start again."
          : "This request has expired. Please start again.",
    );
  }

  return (
    <form className="w-full" onSubmit={submit}>
      {error && (
        <p role="alert" className="mb-4 rounded-lg bg-rose-50 p-3 text-center text-sm font-medium text-rose-800">
          {error}
        </p>
      )}
      <div className="mb-5 flex justify-center gap-2" onPaste={paste}>
        {digits.map((digit, i) => (
          <input
            key={i}
            ref={(el) => (boxes.current[i] = el)}
            aria-label={`Digit ${i + 1}`}
            inputMode="numeric"
            autoComplete={i === 0 ? "one-time-code" : "off"}
            autoFocus={i === 0}
            maxLength={1}
            disabled={busy}
            value={digit}
            onChange={(e) => type(i, e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Backspace" && !digit) boxes.current[i - 1]?.focus();
            }}
            className="h-14 w-11 rounded-lg border border-outline-variant bg-white text-center text-xl font-bold outline-none focus:border-primary focus:ring-1 focus:ring-primary"
          />
        ))}
      </div>
      {DEMO_CODE && (
        <p className="mb-5 text-center text-xs text-on-surface-variant">
          Demo mode: the code is <span className="font-mono font-bold">{DEMO_CODE}</span>
        </p>
      )}
      <button
        type="submit"
        disabled={busy || digits.some((d) => !d)}
        className="w-full rounded-lg bg-primary py-3.5 font-bold text-on-primary transition-colors hover:bg-primary-container disabled:bg-slate-300"
      >
        {busy ? "Verifying..." : "Verify"}
      </button>
      <p className="mt-4 text-center text-xs text-on-surface-variant">
        {notice && <span className="mb-1 block">{notice}</span>}
        <button
          type="button"
          disabled={wait > 0}
          onClick={() => void resend()}
          className="font-semibold text-primary disabled:text-slate-400"
        >
          {wait > 0 ? `Resend code in ${wait}s` : "Resend code"}
        </button>
      </p>
    </form>
  );
}
