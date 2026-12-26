import { formatDateTime } from "../format";

export default function CoolingNotice({ coolingUntil }: { coolingUntil: string }) {
  return (
    <p className="rounded-lg bg-primary-fixed p-4 text-sm text-primary">
      Large transfers to someone you added recently are held until {formatDateTime(coolingUntil)}. If anyone is
      pressuring you to pay, cancel now: the money has not left your account.
    </p>
  );
}
