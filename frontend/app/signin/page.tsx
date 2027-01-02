"use client";

import { useCallback, useEffect, useState } from "react";
import styles from "./signin.module.css";

type Role = "coach" | "player";
type AccountStatus = {
  configured: boolean;
  user: { email: string; name: string; picture: string; role: Role } | null;
};

function returnPath() {
  const requested = new URLSearchParams(window.location.search).get("next") ?? "/";
  try {
    const target = new URL(requested, window.location.origin);
    return target.origin === window.location.origin && target.pathname !== "/signin"
      ? `${target.pathname}${target.search}${target.hash}`
      : "/";
  } catch {
    return "/";
  }
}

export default function SignInPage() {
  const [role, setRole] = useState<Role>("coach");
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [checking, setChecking] = useState(true);
  const [backendProblem, setBackendProblem] = useState<"unavailable" | "outdated" | null>(null);
  const [cancelled, setCancelled] = useState(false);
  const [roleMismatch, setRoleMismatch] = useState<Role | null>(null);

  const checkAccount = useCallback(async () => {
    setChecking(true);
    setBackendProblem(null);
    try {
      const response = await fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" });
      if (response.status === 404) {
        setBackendProblem("outdated");
        setConfigured(null);
        return;
      }
      if (!response.ok) throw new Error("Sign-in service unavailable");
      const account = await response.json() as AccountStatus;
      setConfigured(account.configured);
      if (account.user) window.location.replace(returnPath());
    } catch {
      setBackendProblem("unavailable");
      setConfigured(null);
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setCancelled(params.get("reason") === "cancelled");
    const savedRole = params.get("role");
    if (params.get("reason") === "role_mismatch" && (savedRole === "coach" || savedRole === "player")) {
      setRoleMismatch(savedRole);
      setRole(savedRole);
    }
    void checkAccount();
  }, [checkAccount]);

  return (
    <main className={styles.page}>
      <section className={styles.card} aria-labelledby="signin-title">
        <div className={styles.brandMark} aria-hidden="true">P<span>//</span>P</div>
        <p className={styles.eyebrow}>PLAN//PROOF / ACCOUNT</p>
        <h1 id="signin-title">Sign in to continue</h1>
        <p className={styles.intro}>Your match workspace is private to this signed-in browser session. Continue with Google to open plans, match preparation, and review.</p>

        {checking ? (
          <p className={styles.status} role="status">Checking sign-in service…</p>
        ) : backendProblem === "unavailable" ? (
          <div className={styles.alert} role="alert">
            <strong>Sign-in service unavailable</strong>
            <p>PLAN//PROOF cannot reach the backend to verify your account. Start or restart the backend, then retry. Workspace pages stay locked until a session can be verified.</p>
          </div>
        ) : backendProblem === "outdated" ? (
          <div className={styles.alert} role="alert">
            <strong>Backend needs a restart</strong>
            <p>The backend responded but does not have the Google sign-in status route. Stop the old backend and start this project’s backend from the project root, then retry.</p>
          </div>
        ) : configured === false ? (
          <div className={styles.alert} role="alert">
            <strong>Google sign-in is not configured</strong>
            <p>Add the server-side Google OAuth client ID and secret to the project-root `.env`, register the matching `/api/auth/google/callback` URL in Google Cloud, and restart the backend.</p>
          </div>
        ) : roleMismatch ? (
          <div className={styles.alert} role="alert">
            <strong>This Google account is already registered as {roleMismatch === "coach" ? "a Coach" : "a Player"}.</strong>
            <p>You can’t sign in with this Google account as a different role. The selection below has been set to the saved role; continue with it, or use a different Google account.</p>
          </div>
        ) : (
          <p className={styles.status} role="status">
            {cancelled ? "Google sign-in was cancelled. You can try again when ready." : "Choose a profile role for your first sign-in, then continue with Google."}
          </p>
        )}

        <label className={styles.label} htmlFor="signin-role">Choose your account’s fixed profile role</label>
        <select id="signin-role" className={styles.select} value={role} onChange={(event) => setRole(event.target.value as Role)} disabled={checking || backendProblem !== null || configured !== true}>
          <option value="coach">Coach</option>
          <option value="player">Player</option>
        </select>
        <button
          className={styles.primaryButton}
          type="button"
          disabled={checking || backendProblem !== null || configured !== true}
          onClick={() => window.location.assign(`/api/auth/google/start?role=${role}`)}
        >
          Continue with Google
        </button>
        {(backendProblem !== null || configured === null || configured === false) && (
          <button className={styles.retryButton} type="button" disabled={checking} onClick={() => void checkAccount()}>
            {checking ? "Checking…" : "Retry sign-in check"}
          </button>
        )}
        <p className={styles.privacy}>A Google account can have only one profile role. Your choice is checked at every sign-in and cannot be switched later. The role is a profile label, not a permission level; existing plans remain stored in this browser.</p>
      </section>
    </main>
  );
}