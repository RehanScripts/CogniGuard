export function formatMoney(amount: number | null, currency: string | null = "INR"): string {
  if (amount === null) return "--";
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: currency ?? "INR" }).format(amount);
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return "--";
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

// Transfer states from gateway/app/services/settlement.py, in the customer's words.
const STATUS_LABELS: Record<string, string> = {
  allowed: "Sent",
  cooling: "On hold",
  pending: "Awaiting verification",
  blocked: "Blocked",
  cancelled: "Cancelled",
  failed: "Failed",
};

export function statusLabel(status: string | null): string {
  return STATUS_LABELS[status ?? ""] ?? status ?? "--";
}

const REASONS: Record<string, string> = {
  INSUFFICIENT_FUNDS: "Your balance does not cover this transfer.",
  BENEFICIARY_REQUIRED: "Enter who you want to pay.",
  NOT_PENDING: "This transfer was already cancelled or completed.",
};

export function reasonText(codes: { code: string }[] | undefined): string {
  const known = codes?.map((c) => REASONS[c.code]).find(Boolean);
  return known ?? "This transfer was blocked because it looks unsafe. Your money has not moved.";
}
