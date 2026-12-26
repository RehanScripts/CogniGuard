import { CogniGuard } from "@cogniguard/behavior-sdk";
import { AlertOctagon, CheckCircle2, Clock } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { type PaymentScoreResponse, cancelTransfer, getSessionToken, scorePayment } from "../api";
import CoercionCheck from "../components/CoercionCheck";
import CoolingNotice from "../components/CoolingNotice";
import ManualAmountEntry from "../components/ManualAmountEntry";
import { formatMoney, reasonText } from "../format";
import type { PendingTransfer } from "./StepUp";

interface PaymentLocationState {
  username?: string;
  // Handed back by StepUp.tsx once the code was checked.
  resolved?: PaymentScoreResponse;
  transfer?: PendingTransfer;
}

/**
 * form -> (coercion question) -> (re-type the amount) -> one-time code -> sent or on hold.
 * The questions come *before* the code: they are there to interrupt someone who is being
 * talked through a scam, which only helps while the transfer has not been approved yet.
 */
export default function Payment() {
  const navigate = useNavigate();
  const state = useLocation().state as PaymentLocationState | null;

  const [transfer, setTransfer] = useState<PendingTransfer>(state?.transfer ?? { amount: 0, payee: "" });
  const [amount, setAmount] = useState("");
  const [payee, setPayee] = useState("");
  const [response, setResponse] = useState<PaymentScoreResponse | null>(state?.resolved ?? null);
  const [answered, setAnswered] = useState(false);
  const [retyped, setRetyped] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const controls = response?.txn_controls ?? null;
  const pending = response?.action === "verify";
  const askCoercion = pending && Boolean(controls?.coercion_check) && !answered;
  const askAmount = pending && Boolean(controls?.manual_amount) && !retyped;

  function reset() {
    setResponse(null);
    setAnswered(false);
    setRetyped(false);
    setCancelled(false);
    setError(null);
    setAmount("");
    setPayee("");
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const token = getSessionToken();
    if (!token) {
      navigate("/login");
      return;
    }
    const wanted = { amount: Number(amount), payee: payee.trim() };
    setTransfer(wanted);
    setError(null);
    setBusy(true);
    try {
      const behavior = await CogniGuard.collect("TRANSFER");
      const { status, body } = await scorePayment(token, {
        amount: wanted.amount,
        beneficiary_vpa: wanted.payee,
        transfer_type: "UPI",
        channel: "web",
        behavior,
      });
      if (status === 401) navigate("/login");
      else if (!body.action) setError("Check the payee and the amount, then try again.");
      else setResponse(body);
    } catch {
      setError("Could not reach CogniGuard. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function cancel() {
    const token = getSessionToken();
    if (!token || !response?.transaction_id) return;
    setBusy(true);
    try {
      const { status } = await cancelTransfer(token, response.transaction_id);
      if (status === 200) setCancelled(true);
      else setError("This transfer can no longer be cancelled.");
    } catch {
      setError("Could not reach CogniGuard. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  function goToVerification() {
    navigate("/step-up", {
      state: { challenge: response?.step_up, username: state?.username, entityType: "transaction", transfer },
    });
  }

  const input =
    "mt-1 w-full rounded-lg border border-outline-variant px-3 py-2.5 focus:border-primary focus:outline-none";
  const primary =
    "w-full rounded-lg bg-primary px-3 py-3 font-semibold text-on-primary hover:bg-primary-container disabled:opacity-50";
  const secondary = "w-full rounded-lg border border-outline-variant px-3 py-3 font-semibold text-on-surface";

  function outcome() {
    if (!response) return null;
    if (cancelled) {
      return (
        <Result icon={<CheckCircle2 className="h-10 w-10 text-success-custom" />} title="Transfer cancelled">
          No money left your account.
        </Result>
      );
    }
    if (response.action === "block") {
      return (
        <Result icon={<AlertOctagon className="h-10 w-10 text-secondary" />} title="Transfer blocked">
          {reasonText(response.reason_codes)}
        </Result>
      );
    }
    if (askCoercion) {
      return (
        <CoercionCheck amount={transfer.amount} onConfirm={() => setAnswered(true)} onCancel={() => void cancel()} />
      );
    }
    if (askAmount) {
      return <ManualAmountEntry expectedAmount={transfer.amount} onConfirmed={() => setRetyped(true)} />;
    }
    if (pending) {
      return (
        <>
          {controls?.cooling_until && <CoolingNotice coolingUntil={controls.cooling_until} />}
          <button type="button" className={primary} onClick={goToVerification}>
            Continue to verification
          </button>
          <button type="button" className={secondary} disabled={busy} onClick={() => void cancel()}>
            Cancel transfer
          </button>
        </>
      );
    }
    if (response.status === "cooling" && controls?.cooling_until) {
      return (
        <>
          <Result icon={<Clock className="h-10 w-10 text-primary" />} title="Transfer on hold">
            {formatMoney(transfer.amount)} to {transfer.payee}
          </Result>
          <CoolingNotice coolingUntil={controls.cooling_until} />
          <button type="button" className={secondary} disabled={busy} onClick={() => void cancel()}>
            Cancel transfer
          </button>
        </>
      );
    }
    return (
      <Result icon={<CheckCircle2 className="h-10 w-10 text-success-custom" />} title="Money sent">
        {formatMoney(transfer.amount)} to {transfer.payee}
      </Result>
    );
  }

  const finished = cancelled || (response !== null && !pending);

  return (
    <div className="rounded-xl border border-outline-variant bg-surface-container-lowest p-6 shadow-sm">
      <h1 className="font-headline text-xl font-bold text-on-surface">Transfer money</h1>
      {!response && (
        <form className="mt-4 space-y-4" onSubmit={(e) => void submit(e)}>
          <label className="block text-sm text-on-surface-variant" htmlFor="beneficiary">
            Pay to (UPI ID)
            <input
              id="beneficiary"
              required
              className={input}
              value={payee}
              onChange={(e) => setPayee(e.target.value)}
              placeholder="name@upi"
            />
          </label>
          <label className="block text-sm text-on-surface-variant" htmlFor="amount">
            Amount (₹)
            <input
              id="amount"
              type="number"
              required
              min="1"
              step="0.01"
              className={input}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          <button type="submit" disabled={busy} className={primary}>
            {busy ? "Checking..." : "Send"}
          </button>
        </form>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-secondary">
          {error}
        </p>
      )}
      {response && <div className="mt-4 space-y-3">{outcome()}</div>}
      {finished && (
        <button type="button" className={`${secondary} mt-3`} onClick={reset}>
          New transfer
        </button>
      )}
    </div>
  );
}

function Result({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 py-4 text-center">
      {icon}
      <p className="font-headline text-lg font-bold text-on-surface">{title}</p>
      <p className="text-sm text-on-surface-variant">{children}</p>
    </div>
  );
}
