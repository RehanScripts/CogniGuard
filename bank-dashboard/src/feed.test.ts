import { describe, expect, it } from "vitest";

import type { EventRow } from "./components/EventTable";
import { mergeRow } from "./feed";

const base = { entityType: "login" as const, userId: "u", ts: "2026-06-20T05:00:00Z" };
const score = (entityId: string, key: string): EventRow => ({
  ...base, key, entityId, band: "low", score: 5, action: null, scoreId: `s-${key}`,
});
const decision = (entityId: string, key: string): EventRow => ({
  ...base, key, entityId, band: null, score: null, action: "allow", scoreId: null,
});

describe("mergeRow", () => {
  it("joins the score and the decision of one event, whichever comes first", () => {
    for (const [a, b] of [[score("e1", "1"), decision("e1", "2")], [decision("e1", "1"), score("e1", "2")]]) {
      const rows = mergeRow(mergeRow([], a!), b!);
      expect(rows).toHaveLength(1);
      expect(rows[0]).toMatchObject({ band: "low", score: 5, action: "allow" });
      expect(rows[0]!.scoreId).toBeTruthy();
    }
  });

  it("starts a new row for the next event of the same session and for other events", () => {
    let rows = mergeRow(mergeRow([], score("e1", "1")), decision("e1", "2"));
    rows = mergeRow(rows, score("e1", "3"));
    rows = mergeRow(rows, score("e2", "4"));
    expect(rows.map((r) => r.key)).toEqual(["4", "3", "1"]);
  });
});
