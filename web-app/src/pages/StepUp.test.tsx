import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import StepUp from "./StepUp";

const api = vi.hoisted(() => ({
  verifyStepUp: vi.fn(),
  verifyPaymentStepUp: vi.fn(),
  resendCode: vi.fn(),
}));
vi.mock("../api", async () => ({
  ...(await vi.importActual<typeof import("../api")>("../api")),
  getSessionToken: () => "tok",
  ...api,
}));

function Landed() {
  return <pre data-testid="landed">{JSON.stringify(useLocation().state)}</pre>;
}

function show(state: Record<string, unknown> = {}) {
  render(
    <MemoryRouter
      initialEntries={[
        {
          pathname: "/step-up",
          state: {
            challenge: { challenge_type: "OTP", assurance: "light", challenge_id: "c1" },
            username: "genuine",
            ...state,
          },
        },
      ]}
    >
      <Routes>
        <Route path="/step-up" element={<StepUp />} />
        <Route path="/dashboard" element={<Landed />} />
        <Route path="/transfer" element={<Landed />} />
      </Routes>
    </MemoryRouter>,
  );
}

function enterCode() {
  const first = screen.getByLabelText("Digit 1");
  fireEvent.paste(first, { clipboardData: { getData: () => "123 456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify" }));
}

describe("StepUp", () => {
  beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

  it("accepts a pasted code and opens the session", async () => {
    api.verifyStepUp.mockResolvedValue({ status: 200, body: { action: "allow", session_token: "t" } });
    show();
    enterCode();
    await screen.findByTestId("landed");
    expect(api.verifyStepUp).toHaveBeenCalledWith("c1", "123456");
  });

  it("tells a wrong code from a blocked sign-in", async () => {
    api.verifyStepUp.mockResolvedValueOnce({ status: 401, body: { action: "verify" } });
    show();
    enterCode();
    expect(await screen.findByText(/incorrect code/i)).toBeInTheDocument();
    api.verifyStepUp.mockResolvedValueOnce({ status: 401, body: { action: "block" } });
    enterCode();
    expect(await screen.findByText(/sign-in was blocked/i)).toBeInTheDocument();
  });

  it("takes the transfer details back to the transfer page", async () => {
    api.verifyPaymentStepUp.mockResolvedValue({ status: 200, body: { action: "allow", status: "cooling" } });
    show({ entityType: "transaction", transfer: { amount: 50000, payee: "a@upi" } });
    enterCode();
    await waitFor(() => expect(api.verifyPaymentStepUp).toHaveBeenCalledWith("tok", "c1", "123456"));
    expect(JSON.parse((await screen.findByTestId("landed")).textContent!)).toMatchObject({
      transfer: { amount: 50000, payee: "a@upi" },
      resolved: { status: "cooling" },
    });
  });
});
