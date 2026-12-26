import { CogniGuard } from "@cogniguard/behavior-sdk";
import { useEffect, useState } from "react";

import { clearSessionToken, getSessionToken, ingestBehavior } from "../api";

/**
 * Sends the behaviour captured since the last tick for re-scoring (POST /behavior/ingest).
 * `sessionTerminated` turns true once the gateway has ended the session: either this call was
 * answered with `reauth`, or the token was already revoked elsewhere (401).
 */
export function useSessionIngest(intervalMs = 10_000): { sessionTerminated: boolean } {
  const [sessionTerminated, setSessionTerminated] = useState(false);

  useEffect(() => {
    const tick = async () => {
      const token = getSessionToken();
      if (!token) return;
      try {
        const payload = await CogniGuard.collect("VIEW_BALANCE");
        const { status, body } = await ingestBehavior(token, payload);
        if (status === 401 || (status === 200 && body.reauth)) {
          clearSessionToken();
          setSessionTerminated(true);
        }
      } catch {
        // A lost tick is fine; the next one carries on.
      }
    };
    const timer = setInterval(() => void tick(), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);

  return { sessionTerminated };
}
