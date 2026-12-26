import type { EventRow } from "./components/EventTable";

const MAX_ROWS = 200;

/** Every scored event arrives as two messages, the score and the decision, in either order.
 * They belong in one row. */
export function mergeRow(rows: EventRow[], row: EventRow): EventRow[] {
  const i = rows.findIndex(
    (r) =>
      r.entityId === row.entityId &&
      ((r.action === null && row.action !== null) || (r.band === null && row.band !== null)),
  );
  if (i < 0) return [row, ...rows].slice(0, MAX_ROWS);
  const other = rows[i]!;
  const merged: EventRow = {
    ...other,
    band: other.band ?? row.band,
    score: other.score ?? row.score,
    action: other.action ?? row.action,
    scoreId: other.scoreId ?? row.scoreId,
  };
  return rows.map((r, j) => (j === i ? merged : r));
}
