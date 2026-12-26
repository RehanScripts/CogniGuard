import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getSessionToken, setSessionToken } from "../api";
import SecureArea from "./SecureArea";

const sdk = vi.hoisted(() => ({ attach: vi.fn(), detach: vi.fn(), collect: vi.fn().mockResolvedValue({}) }));
vi.mock("@cogniguard/behavior-sdk", () => ({ CogniGuard: sdk }));

const { ingest } = vi.hoisted(() => ({ ingest: vi.fn() }));
vi.mock("../api", async () => ({
  ...(await vi.importActual<typeof import("../api")>("../api")),
  ingestBehavior: ingest,
}));

function SignIn() {
  return <p>sign in {JSON.stringify(useLocation().state)}</p>;
}

function show() {
  render(
    <MemoryRouter initialEntries={["/dashboard"]}>
      <Routes>
        <Route element={<SecureArea />}>
          <Route path="/dashboard" element={<p>balance</p>} />
        </Route>
        <Route path="/login" element={<SignIn />} />
      </Routes>
    </MemoryRouter>,
  );
}

const tick = () => act(() => vi.advanceTimersByTimeAsync(10_000));

describe("SecureArea", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    sessionStorage.clear();
  });

  it("sends visitors without a session to sign in", () => {
    show();
    expect(screen.getByText(/sign in/)).toBeInTheDocument();
  });

  it("captures behaviour, tolerates a lost tick, and leaves when the gateway ends the session", async () => {
    setSessionToken("tok");
    show();
    expect(sdk.attach).toHaveBeenCalledWith(document.body, { page: "/dashboard" });

    ingest.mockRejectedValueOnce(new Error("offline"));
    await tick();
    ingest.mockResolvedValueOnce({ status: 200, body: { reauth: false } });
    await tick();
    expect(screen.getByText("balance")).toBeInTheDocument();

    ingest.mockResolvedValueOnce({ status: 200, body: { reauth: true } });
    await tick();
    expect(screen.getByText('sign in {"terminated":true}')).toBeInTheDocument();
    expect(getSessionToken()).toBeNull();
  });
});
