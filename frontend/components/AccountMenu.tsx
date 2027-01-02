"use client";

import { useCallback, useEffect, useState } from "react";
import styles from "./AccountMenu.module.css";

type Role = "coach" | "player";
type AccountUser = { email: string; name: string; picture: string; role: Role };
type AccountState = { configured: boolean; user: AccountUser | null };

export default function AccountMenu() {
  const [account, setAccount] = useState<AccountState | null>(null);
  const [selectedRole, setSelectedRole] = useState<Role>("coach");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(true);

  const checkAccount = useCallback(async () => {
    setChecking(true);
    setError("");
    try {
      const response = await fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" });
      if (!response.ok) throw new Error("Account status is unavailable.");
      setAccount(await response.json() as AccountState);
    } catch {
      setError("Sign-in status is unavailable. Check that the backend is running, then retry.");
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void checkAccount();
    const authError = new URLSearchParams(window.location.search).get("auth_error");
    if (authError === "cancelled") setError("Google sign-in was cancelled.");
  }, [checkAccount]);

  async function signOut() {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
      if (!response.ok) throw new Error("Could not sign out. Please try again.");
      window.location.assign("/signin?reason=login");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={styles.account} role="group" aria-label="Google account">
      {account?.user ? (
        <>
          <span className={styles.name} title={account.user.email}>{account.user.name}</span>
          <span id="account-role" className={styles.roleBadge} aria-label={`Fixed profile role: ${account.user.role}`}>
            {account.user.role === "coach" ? "Coach" : "Player"}
          </span>
          <button className={styles.secondaryButton} type="button" disabled={busy} onClick={signOut}>Sign out</button>
        </>
      ) : (
        <>
          {!account && checking && <span role="status">Checking sign-in…</span>}
          <label className={styles.visuallyHidden} htmlFor="signin-role">Sign in as</label>
          <select
            id="signin-role"
            className={styles.roleSelect}
            aria-label="Choose your profile role"
            value={selectedRole}
            disabled={!account?.configured || busy}
            onChange={(event) => setSelectedRole(event.target.value as Role)}
          >
            <option value="coach">Coach</option>
            <option value="player">Player</option>
          </select>
          <button
            className={styles.signInButton}
            type="button"
            disabled={!account?.configured || busy}
            title={account?.configured ? "Continue with Google" : "Set the Google OAuth values in the backend .env file."}
            onClick={() => window.location.assign(`/api/auth/google/start?role=${selectedRole}`)}
          >
            {account?.configured ? "Sign in with Google" : "Google sign-in off"}
          </button>
          {account && !account.configured && <span className={styles.hint}>Add Google OAuth settings to the backend `.env`.</span>}
          {!account && !checking && <button className={styles.secondaryButton} type="button" onClick={() => void checkAccount()}>Retry sign-in check</button>}
        </>
      )}
      {error && <span className={styles.error} role="status">{error}</span>}
    </div>
  );
}