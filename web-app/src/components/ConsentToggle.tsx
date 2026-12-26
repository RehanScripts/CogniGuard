import { useState } from "react";

import { getSessionToken, setConsent } from "../api";

/** Lets a signed-in customer switch behavioural profiling on or off (DPDP Act consent). */
export default function ConsentToggle({ username }: { username: string }) {
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function change(action: "GRANT" | "WITHDRAW") {
    const token = getSessionToken();
    if (!token) return;
    setBusy(true);
    try {
      const { status } = await setConsent(username, action, { token });
      if (status !== 200) setMessage("Could not change your consent. Please try again.");
      else if (action === "GRANT") setMessage("Behavioural protection is on.");
      else setMessage("Consent withdrawn. Your typing profile and samples have been deleted.");
    } catch {
      setMessage("Could not change your consent. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  const button = "rounded-lg border border-outline-variant px-3 py-1.5 text-xs font-semibold hover:border-primary";
  return (
    <div className="text-sm text-on-surface-variant">
      <p className="mb-3">
        CogniGuard learns how you type and move the pointer to recognise when someone else is using
        your account. Withdrawing consent deletes what it learned.
      </p>
      <div className="flex gap-2">
        <button type="button" disabled={busy} className={button} onClick={() => void change("GRANT")}>
          Allow
        </button>
        <button type="button" disabled={busy} className={button} onClick={() => void change("WITHDRAW")}>
          Withdraw consent
        </button>
      </div>
      {message && <p className="mt-2 text-xs">{message}</p>}
    </div>
  );
}
