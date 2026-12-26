import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setAdminToken } from "./api";
import { type SocFeedEvent, connectSocFeed, isDecisionEvent, isRiskScoreEvent } from "./ws";

const decisionEvent: SocFeedEvent = {
  entity_type: "login",
  entity_id: "abc",
  action: "verify",
  required_factors: ["OTP"],
  reason_codes: [],
  ts: "2026-06-20T05:00:00Z",
};

const riskScoreEvent: SocFeedEvent = {
  entity_type: "login",
  entity_id: "abc",
  behavior_score: 0.1,
  device_score: 0.0,
  transaction_score: 0.0,
  final_risk_score: 10,
  risk_band: "low",
  model_version: "xgboost_txn@2026-06-17",
  ts: "2026-06-20T05:00:00Z",
};

describe("soc feed event classification", () => {
  it("classifies a message with `action` as a DecisionEvent", () => {
    expect(isDecisionEvent(decisionEvent)).toBe(true);
    expect(isRiskScoreEvent(decisionEvent)).toBe(false);
  });

  it("classifies a message with `final_risk_score` as a RiskScoreEvent", () => {
    expect(isRiskScoreEvent(riskScoreEvent)).toBe(true);
    expect(isDecisionEvent(riskScoreEvent)).toBe(false);
  });
});

describe("connectSocFeed", () => {
  class FakeSocket {
    static all: FakeSocket[] = [];
    sent: string[] = [];
    onopen?: () => void;
    onclose?: (e: { code: number }) => void;
    onmessage?: (e: { data: string }) => void;
    constructor() {
      FakeSocket.all.push(this);
    }
    send(data: string) {
      this.sent.push(data);
    }
    close() {}
  }

  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("WebSocket", FakeSocket);
    FakeSocket.all = [];
    setAdminToken("jwt");
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("authenticates first, reports open only when accepted, and reconnects", () => {
    const status = vi.fn();
    const events = vi.fn();
    const stop = connectSocFeed(events, status);
    const first = FakeSocket.all[0]!;
    first.onopen!();
    expect(first.sent).toEqual(['{"token":"jwt"}']);
    expect(status).not.toHaveBeenCalled();
    first.onmessage!({ data: '{"event_type":"ready"}' });
    expect(status).toHaveBeenLastCalledWith("open");
    first.onmessage!({ data: JSON.stringify(decisionEvent) });
    expect(events).toHaveBeenCalledTimes(1);

    first.onclose!({ code: 1006 });
    expect(status).toHaveBeenLastCalledWith("closed");
    vi.advanceTimersByTime(1000);
    expect(FakeSocket.all).toHaveLength(2);
    stop();
  });

  it("does not hammer the gateway when the token is refused", () => {
    connectSocFeed(vi.fn());
    FakeSocket.all[0]!.onclose!({ code: 4401 });
    vi.advanceTimersByTime(60_000);
    expect(FakeSocket.all).toHaveLength(1);
  });
});
