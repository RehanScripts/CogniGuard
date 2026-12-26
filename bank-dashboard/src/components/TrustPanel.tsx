// Identity-verification panel: the live Trust Score, per-user
// Behavior Match, and Device Trust for the most recent risk-score event. Fed from the
// SOC WS feed (ws.ts RiskScoreEvent) -- behavior_match_score is null until the entity's
// user is enrolled (cold-start), shown as "calibrating".
import type { RiskScoreEvent } from "../ws";

function Gauge({
  label,
  value,
  suffix = "/100",
  higherIsWorse = false,
}: {
  label: string;
  value: number | null | undefined;
  suffix?: string;
  higherIsWorse?: boolean;
}) {
  const known = value !== null && value !== undefined;
  const v = known ? value : 0;
  const health = higherIsWorse ? 100 - v : v;
  const barColor = !known
    ? "bg-soc-border"
    : health >= 70
      ? "bg-soc-success"
      : health >= 40
        ? "bg-soc-warning"
        : "bg-soc-danger";

  return (
    <div>
      <div className="mb-1 flex items-center justify-between text-xs">
        <span className="text-soc-muted">{label}</span>
        <span className="font-semibold text-soc-text">
          {known ? `${v.toFixed(0)}${suffix}` : "calibrating…"}
        </span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-soc-elevated">
        <div
          className={`h-1.5 rounded-full transition-all duration-700 ${barColor}`}
          style={{ width: `${Math.max(0, Math.min(100, v))}%` }}
        />
      </div>
    </div>
  );
}

export default function TrustPanel({ latest }: { latest: RiskScoreEvent | null }) {
  if (!latest) {
    return <p className="text-sm text-soc-muted">Awaiting scored events…</p>;
  }
  return (
    <div className="space-y-3">
      <p className="font-mono text-xs text-soc-muted capitalize">
        {latest.entity_type}
        {latest.entity_id ? ` · ${latest.entity_id.slice(0, 8)}` : ""}
      </p>
      <Gauge label="Trust Score" value={latest.trust_score} />
      <Gauge label="Behavior Match" value={latest.behavior_match_score} suffix="%" />
      <Gauge label="Device Trust" value={latest.device_score} />
      <Gauge label="Risk" value={latest.final_risk_score} higherIsWorse />
    </div>
  );
}
