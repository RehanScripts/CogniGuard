import { CogniGuard } from "@cogniguard/behavior-sdk";
import { AlertOctagon, ArrowRight, Clock, Eye, EyeOff, Lock, User } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import {
  type Hardening,
  login,
  setSessionToken,
} from "../api";
import BrandMark, { BANK_NAME } from "../components/BrandMark";
import Footer from "../components/Footer";

export default function Login() {
  const navigate = useNavigate();
  const arrival = useLocation().state as { registered?: boolean; terminated?: boolean; username?: string } | null;
  const formRef = useRef<HTMLFormElement>(null);
  const [username, setUsername] = useState(arrival?.username ?? "");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hardening, setHardening] = useState<Hardening | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (formRef.current) {
      CogniGuard.attach(formRef.current, { page: "login" });
    }
    return () => CogniGuard.detach();
  }, []);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setHardening(null);
    setBusy(true);
    try {
      const behavior = await CogniGuard.collect("LOGIN");
      const { body } = await login(username, password, behavior);

      const trust = {
        trustScore: body.trust_score,
        behaviorMatch: body.behavior_match_score,
        enrollment: body.enrollment,
      };
      if (body.action === "verify") {
        navigate("/step-up", {
          state: {
            challenge: body.step_up,
            requiredFactors: body.required_factors,
            username,
            ...trust,
          },
        });
        return;
      }
      if (body.action === "block") {
        setHardening(body.hardening);
        const code = body.reason_codes[0]?.code;
        setError(
          code === "BAD_CREDENTIALS"
            ? "Wrong username or password."
            : code === "ACCOUNT_NOT_ACTIVE"
              ? "Confirm your email address before signing in."
              : code === "LOCKOUT"
                ? "Too many attempts from this device. Please wait before trying again."
                : "This sign-in was blocked because it does not look like you.",
        );
        return;
      }
      if (body.session_token) {
        setSessionToken(body.session_token);
      }
      navigate("/dashboard", { state: { username, ...trust } });
    } catch {
      setError("Could not reach CogniGuard. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative flex min-h-screen flex-col overflow-hidden bg-background-custom font-sans">
      {/* Subtle background pattern -- CSS-only, no external photo */}
      <div
        className="pointer-events-none absolute inset-0 z-0 opacity-10"
        style={{ backgroundImage: "radial-gradient(circle at 2px 2px, #c1c7d3 1px, transparent 0)", backgroundSize: "24px 24px" }}
      />

      <div className="z-10 flex flex-grow items-center justify-center px-4 py-12 md:px-8">
        <div className="flex w-full max-w-6xl flex-col items-center justify-center gap-8 lg:flex-row">
          {/* Login card */}
          <div className="w-full max-w-[440px] rounded-xl border border-outline-variant bg-surface-container-lowest p-8 shadow-xl transition-transform duration-300 hover:scale-[1.01] md:p-10">
            <div className="mb-8 flex flex-col items-center">
              <div className="mb-4">
                <BrandMark size="lg" />
              </div>
              <h1 className="font-headline text-2xl font-bold tracking-tight text-primary">
                {BANK_NAME}
              </h1>
              <p className="mt-1 text-center text-xs font-medium uppercase tracking-widest text-on-surface-variant">
                Demo internet banking
              </p>
            </div>

            {arrival?.registered && !error && (
              <p className="mb-6 rounded-lg bg-emerald-50 p-4 text-sm text-emerald-900">
                Your account is ready. Sign in to get started.
              </p>
            )}
            {arrival?.terminated && !error && (
              <p role="alert" className="mb-6 rounded-lg bg-amber-50 p-4 text-sm text-amber-900">
                You were signed out because the activity in your session no longer looked like you. If it was you,
                just sign in again.
              </p>
            )}
            {error && (
              <div className="mb-6 flex gap-3 rounded-lg border border-rose-200 bg-rose-50 p-4 text-xs leading-relaxed text-rose-800">
                <AlertOctagon className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
                <div>
                  <p className="font-semibold text-rose-900">{error}</p>
                  {hardening && (
                    <p className="mt-2 flex w-max items-center gap-1.5 rounded bg-rose-100/60 px-2 py-0.5 font-mono font-bold text-rose-700">
                      <Clock className="h-3.5 w-3.5" />
                      {hardening.action.toLowerCase()} &middot; retry after {hardening.retry_after_s}s
                    </p>
                  )}
                </div>
              </div>
            )}

            <form ref={formRef} className="space-y-5" onSubmit={handleSubmit}>
              <div className="space-y-1.5">
                <label className="block text-xs font-semibold text-on-surface-variant" htmlFor="username">
                  Username
                </label>
                <div className="group relative rounded-lg">
                  <User aria-hidden className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-outline transition-colors group-focus-within:text-primary" />
                  <input
                    id="username"
                    name="username"
                    className="w-full rounded-lg border border-outline-variant bg-white py-3 pl-10 pr-4 text-sm outline-none transition-all placeholder:text-slate-300 focus:border-primary focus:ring-1 focus:ring-primary"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                  />
                </div>
              </div>

              <div className="space-y-1.5">
                <label className="block text-xs font-semibold text-on-surface-variant" htmlFor="password">
                  Password
                </label>
                <div className="group relative rounded-lg">
                  <Lock className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-outline transition-colors group-focus-within:text-primary" />
                  <input
                    id="password"
                    name="password"
                    type={showPassword ? "text" : "password"}
                    className="w-full rounded-lg border border-outline-variant bg-white py-3 pl-10 pr-10 text-sm outline-none transition-all placeholder:text-slate-300 focus:border-primary focus:ring-1 focus:ring-primary"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-outline transition-colors hover:text-on-surface"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <button
                type="submit"
                disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-primary py-3.5 text-sm font-bold text-on-primary shadow-md transition-all hover:bg-primary-container active:scale-[0.99] disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                {busy ? (
                  <span className="flex items-center gap-2">
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                    Analyzing keystrokes...
                  </span>
                ) : (
                  <>
                    <span>Secure Login</span>
                    <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </button>
            </form>

            {import.meta.env.VITE_DEMO_OTP && (
              <p className="mt-5 rounded-lg bg-surface-container-low p-3 text-center text-xs text-on-surface-variant">
                Demo customer: <span className="font-mono font-bold">genuine</span> /{" "}
                <span className="font-mono font-bold">Passw0rd!</span>
              </p>
            )}

            <div className="mt-4 text-center text-xs text-on-surface-variant">
              New to {BANK_NAME}?{" "}
              <button
                type="button"
                className="font-semibold text-primary hover:underline"
                onClick={() => navigate("/signup")}
              >
                Create account
              </button>
            </div>
          </div>

          {/* Right side: real-time behavioral capture status */}
          <div className="flex w-full max-w-sm flex-col gap-4">
            <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs leading-relaxed text-slate-600 shadow-sm">
              <h3 className="font-headline mb-2 text-sm font-bold text-slate-900">CogniGuard Behavioral Engine</h3>
              <p>
                Every keystroke and pointer movement on this form is captured on-device and signed
                before submission: when keys go down and up, never which password characters you typed.
                A familiar pattern signs straight in, an unfamiliar one triggers an extra check.
              </p>
            </div>
          </div>
        </div>
      </div>

      <div className="z-10">
        <Footer />
      </div>
    </div>
  );
}
