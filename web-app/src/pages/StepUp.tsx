import { Shield } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { type StepUpChallenge, getSessionToken, setSessionToken, verifyPaymentStepUp, verifyStepUp } from "../api";
import OneTimeCode from "../components/OneTimeCode";

export interface PendingTransfer {
  amount: number;
  payee: string;
}

interface StepUpLocationState {
  challenge: StepUpChallenge | null;
  username: string;
  // A login step-up (default) ends in a new session; a transaction step-up resumes the
  // transfer that is waiting.
  entityType?: "login" | "transaction";
  transfer?: PendingTransfer;
}

export default function StepUp() {
  const navigate = useNavigate();
  const state = useLocation().state as StepUpLocationState | null;
  const challenge = state?.challenge ?? null;
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(code: string) {
    if (!challenge) return;
    setBusy(true);
    setError(null);
    try {
      if (state?.entityType === "transaction") {
        const { status, body } = await verifyPaymentStepUp(getSessionToken() ?? "", challenge.challenge_id, code);
        if (body.action === "verify") {
          setError("Incorrect code, try again.");
          return;
        }
        if (status === 404) {
          setError("This code has expired. Please start the transfer again.");
          return;
        }
        navigate("/transfer", {
          replace: true,
          state: { username: state.username, resolved: body, transfer: state.transfer },
        });
        return;
      }
      const { status, body } = await verifyStepUp(challenge.challenge_id, code);
      if (body.action === "allow" && body.session_token) {
        setSessionToken(body.session_token);
        navigate("/dashboard", {
          replace: true,
          state: { username: state?.username, enrollment: body.enrollment },
        });
      } else if (body.action === "verify") {
        setError("Incorrect code, try again.");
      } else {
        setError(
          status === 404
            ? "This code has expired. Please sign in again."
            : "Too many wrong codes. For your safety this sign-in was blocked.",
        );
      }
    } catch {
      setError("Could not reach CogniGuard. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-background-custom px-4 py-12">
      <main className="w-full max-w-[440px] rounded-xl border border-outline-variant bg-surface-container-lowest p-8 shadow-lg">
        {challenge ? (
          <>
            <Shield className="mx-auto mb-4 h-10 w-10 text-primary" aria-hidden />
            <h1 className="font-headline mb-2 text-center text-2xl font-bold text-on-surface">Verify it's you</h1>
            <p className="mb-6 text-center text-sm text-on-surface-variant">
              Something about this {state?.entityType === "transaction" ? "transfer" : "sign-in"} is unusual. Enter
              the 6-digit code we sent to your registered email.
            </p>
            <OneTimeCode
              challengeId={challenge.challenge_id}
              busy={busy}
              error={error}
              onSubmit={(code) => void submit(code)}
            />
          </>
        ) : (
          <p className="text-center">Nothing to verify.</p>
        )}
        <button
          type="button"
          className="mt-6 w-full text-center text-sm font-medium text-primary"
          onClick={() => navigate(state?.entityType === "transaction" ? "/dashboard" : "/login")}
        >
          {state?.entityType === "transaction" ? "Back to dashboard" : "Back to sign in"}
        </button>
      </main>
    </div>
  );
}
