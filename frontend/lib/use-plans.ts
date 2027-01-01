"use client";

import { useCallback, useEffect, useState } from "react";
import { getPlanStore, PLAN_STORAGE_KEY, type PlanCollection } from "./plan-store";

export function usePlans() {
  const [state, setState] = useState<PlanCollection | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(() => {
    try {
      setState(getPlanStore().load());
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not read plans stored in this browser.");
      setState(null);
    }
  }, []);

  useEffect(() => {
    refresh();
    const handleStorage = (event: StorageEvent) => {
      if (event.key === PLAN_STORAGE_KEY || event.key === null) refresh();
    };
    window.addEventListener("storage", handleStorage);
    return () => window.removeEventListener("storage", handleStorage);
  }, [refresh]);

  const save = useCallback((next: PlanCollection) => {
    try {
      const saved = getPlanStore().save(next);
      setState({ ...saved, plans: [...saved.plans] });
      setError("");
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save this plan on this device.");
      return false;
    }
  }, []);

  return { state, error, refresh, save };
}