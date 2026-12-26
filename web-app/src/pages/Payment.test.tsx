import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Payment from "./Payment";

vi.mock("@cogniguard/behavior-sdk", () => ({
  CogniGuard: { collect: vi.fn().mockResolvedValue({}) },
}));

const api = vi.hoisted(() => ({ scorePayment: vi.fn(), cancelTransfer: vi.fn() }));
vi.mock("../api", async () => ({
  ...(await vi.importActual<typeof import("../api")>("../api")),
  getSessionToken: () => "tok",
  ...api,
}));

const held = {
  action: "verify",
  status: "pending",
  transaction_id: "t1",
  step_up: { challenge_type: "OTP", assurance: "strong", challenge_id: "c1" },
  txn_controls: {
    coercion_check: true,
    manual_amount: true,
    cooling_until: "2026-06-20T06:00:00Z",
    reconfirm: null,
  },
};

function show(state?: object) {
  render(
    <MemoryRouter initialEntries={[{ pathname: "/transfer", state }]}>
      <Payment />
    </MemoryRouter>,
  );
}

function send(amount = "5000") {
  fireEvent.change(screen.getByLabelText(/pay to/i), { target: { value: "payee@upi" } });
  fireEvent.change(screen.getByLabelText(/amount/i), { target: { value: amount } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

describe("Payment", () => {
  beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

  it("asks both questions before offering the code", async () => {
    api.scorePayment.mockResolvedValue({ status: 200, body: held });
    show();
    send();
    expect(await screen.findByText(/is someone instructing you/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /continue to verification/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /no, this is genuinely me/i }));
    const confirm = screen.getByRole("button", { name: /confirm amount/i });
    fireEvent.change(screen.getByPlaceholderText("₹5000"), { target: { value: "500" } });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText("₹5000"), { target: { value: "5000" } });
    fireEvent.click(confirm);
    expect(screen.getByRole("button", { name: /continue to verification/i })).toBeInTheDocument();
  });

  it("cancels on the server when the customer admits to being pressured", async () => {
    api.scorePayment.mockResolvedValue({ status: 200, body: held });
    api.cancelTransfer.mockResolvedValue({ status: 200, body: { status: "cancelled" } });
    show();
    send();
    fireEvent.click(await screen.findByRole("button", { name: /being told what to do/i }));
    expect(await screen.findByText(/transfer cancelled/i)).toBeInTheDocument();
    expect(api.cancelTransfer).toHaveBeenCalledWith("tok", "t1");
  });

  it("confirms a clean transfer", async () => {
    api.scorePayment.mockResolvedValue({
      status: 200,
      body: { action: "allow", status: "allowed", txn_controls: null },
    });
    show();
    send();
    expect(await screen.findByText(/money sent/i)).toBeInTheDocument();
    expect(screen.getByText(/5,000\.00 to payee@upi/)).toBeInTheDocument();
  });

  it("explains an insufficient balance instead of calling it fraud", async () => {
    api.scorePayment.mockResolvedValue({
      status: 422,
      body: { action: "block", reason_codes: [{ code: "INSUFFICIENT_FUNDS" }] },
    });
    show();
    send();
    expect(await screen.findByText(/does not cover/i)).toBeInTheDocument();
  });

  it("shows the hold, with amount and payee, after the code was accepted", () => {
    show({
      resolved: { ...held, action: "allow", status: "cooling" },
      transfer: { amount: 50000, payee: "a@upi" },
    });
    expect(screen.getByText(/transfer on hold/i)).toBeInTheDocument();
    expect(screen.getByText(/50,000\.00 to a@upi/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /cancel transfer/i })).toBeInTheDocument();
  });
});
