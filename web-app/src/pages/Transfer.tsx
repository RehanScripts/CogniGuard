import { useLocation, useNavigate } from "react-router-dom";

import AppHeader from "../components/AppHeader";
import Footer from "../components/Footer";
import Payment from "./Payment";

export default function Transfer() {
  const navigate = useNavigate();
  const username = (useLocation().state as { username?: string } | null)?.username;

  return (
    <div className="flex min-h-screen flex-col bg-background-custom">
      <AppHeader username={username} />
      <div className="mx-auto mt-8 w-full max-w-md flex-1 px-4 pb-8">
        <button
          type="button"
          className="mb-4 text-sm font-medium text-primary"
          onClick={() => navigate("/dashboard", { state: { username } })}
        >
          ← Back to dashboard
        </button>
        <Payment />
      </div>
      <Footer />
    </div>
  );
}
