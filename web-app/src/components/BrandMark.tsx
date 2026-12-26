import { Landmark } from "lucide-react";

/** Fictional bank used for the demo. Not affiliated with any real institution. */
export const BANK_NAME = "CogniBank";

export default function BrandMark({ size = "md" }: { size?: "md" | "lg" }) {
  const box = size === "lg" ? "h-16 w-16 rounded-2xl" : "h-9 w-9 rounded-lg";
  const icon = size === "lg" ? "h-8 w-8" : "h-5 w-5";
  return (
    <span className={`flex items-center justify-center bg-primary text-on-primary ${box}`}>
      <Landmark className={icon} aria-hidden />
    </span>
  );
}
