import { BANK_NAME } from "./BrandMark";

export default function Footer() {
  return (
    <footer className="mt-auto border-t border-outline-variant bg-surface-container-lowest py-5 text-center text-xs text-on-surface-variant">
      {BANK_NAME} is a fictional bank built to demonstrate CogniGuard. No real accounts, no real money.
    </footer>
  );
}
