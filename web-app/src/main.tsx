import React from "react";
import ReactDOM from "react-dom/client";
import { Navigate, Route, BrowserRouter, Routes } from "react-router-dom";

import { CogniGuard } from "@cogniguard/behavior-sdk";

import { API_BASE } from "./api";
import SecureArea from "./components/SecureArea";
import "./index.css";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Profile from "./pages/Profile";
import Security from "./pages/Security";
import Signup from "./pages/Signup";
import StepUp from "./pages/StepUp";
import Transactions from "./pages/Transactions";
import Transfer from "./pages/Transfer";

// Once, before any page renders: a reload can land on any route.
CogniGuard.init({ apiBase: API_BASE });

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/signup" element={<Signup />} />
        <Route path="/step-up" element={<StepUp />} />
        <Route element={<SecureArea />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/transfer" element={<Transfer />} />
          <Route path="/transactions" element={<Transactions />} />
          <Route path="/security" element={<Security />} />
          <Route path="/profile" element={<Profile />} />
        </Route>
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    </BrowserRouter>
  </React.StrictMode>,
);
