import { CogniGuard } from "@cogniguard/behavior-sdk";
import { useEffect } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";

import { getSessionToken } from "../api";
import { useSessionIngest } from "../hooks/useSessionIngest";

/**
 * Wraps every signed-in page: no session, no page; and while there is one, whatever the
 * customer types or does with the pointer keeps being scored. If the gateway decides this is
 * no longer the same person it has already ended the session, so all that is left to do here
 * is say so.
 */
export default function SecureArea() {
  const { pathname } = useLocation();
  const { sessionTerminated } = useSessionIngest();

  useEffect(() => {
    CogniGuard.attach(document.body, { page: pathname });
    return () => CogniGuard.detach();
  }, [pathname]);

  if (sessionTerminated) return <Navigate to="/login" replace state={{ terminated: true }} />;
  return getSessionToken() ? <Outlet /> : <Navigate to="/login" replace />;
}
