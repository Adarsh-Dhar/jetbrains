"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { getPlanStore, type MatchDetails, type StrategyPlan } from "../lib/plan-store";
import { usePlans } from "../lib/use-plans";

const planTitle = (plan: StrategyPlan) => plan.match.Opponent?.trim() || "Untitled match";
const count = (plan: StrategyPlan, section: string) => plan.l[section]?.filter((item) => item.status !== "Rejected").length ?? 0;

const stages = [
  { slug: "plan", label: "Plan", description: "Define the strategy" },
  { slug: "implement", label: "Implement", description: "Brief the team" },
  { slug: "proof", label: "Proof", description: "Review the evidence" },
];

export default function PlansPage() {
  const router = useRouter();
  const { state, error, save } = usePlans();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [formError, setFormError] = useState("");
  const [form, setForm] = useState<MatchDetails>({ Game: "1", Format: "Best of 1", Side: "Blue" });
  const backupInput = useRef<HTMLInputElement>(null);
  const plans = state?.plans ?? [];

  useEffect(() => {
    if (!dialogOpen) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDialogOpen(false);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [dialogOpen]);

  function createPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!state) return;
    try {
      const store = getPlanStore();
      const plan = store.createPlan(form);
      const next = store.addPlan(state, plan);
      if (!save(next)) return;
      setDialogOpen(false);
      router.push(`/plans/${encodeURIComponent(plan.id)}`);
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : "Could not create the plan.");
    }
  }

  function change(field: keyof MatchDetails, value: string) {
    setForm((current) => ({ ...current, [field]: value }));
  }

  function exportBackup() {
    if (!state) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(state, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "planproof-backup.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  async function importBackup(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file || !state) return;
    try {
      const backup = JSON.parse(await file.text()) as { plans?: StrategyPlan[] };
      if (!Array.isArray(backup.plans)) throw new Error("That file is not a PLAN//PROOF plan backup.");
      const next = getPlanStore().importPlans(state, backup.plans);
      if (save(next)) setFormError("Backup imported. Existing plans were kept; duplicate IDs were assigned new IDs.");
    } catch (reason) {
      setFormError(reason instanceof Error ? reason.message : "Could not import that plan backup.");
    } finally {
      event.target.value = "";
    }
  }

  return (
    <div className="plans-page">
      <section className="plans-hero">
        <div>
          <p className="eyebrow">MATCH WORKSPACE / LOCAL PLANS</p>
          <h1>Every match starts<br /><span>with a plan.</span></h1>
          <p className="page-description">Create a dedicated workspace for each game. Keep its strategy, player briefing, match evidence, and review together from start to finish.</p>
        </div>
        <div className="plans-hero-actions"><button className="secondary-button" type="button" onClick={() => backupInput.current?.click()} disabled={!state}>Import backup</button><button className="secondary-button" type="button" onClick={exportBackup} disabled={!state || plans.length === 0}>Export backup</button><button className="primary-link" type="button" onClick={() => { setFormError(""); setDialogOpen(true); }}>Create a plan <span aria-hidden="true">＋</span></button><input ref={backupInput} className="visually-hidden" type="file" accept="application/json,.json" onChange={importBackup} hidden /></div>
      </section>

      {error && <p className="store-message" role="alert">{error}</p>}
      {formError && !dialogOpen && <p className="store-message" role="status">{formError}</p>}
      <div className="plans-section-heading">
        <div><p className="eyebrow">YOUR WORKSPACE</p><h2>{state === null ? "Loading plans…" : `${plans.length} ${plans.length === 1 ? "plan" : "plans"}`}</h2></div>
        <span className="section-aside">SAVED IN THIS BROWSER</span>
      </div>

      {!state && !error && <div className="empty-plans">Reading your saved plans…</div>}
      {state && plans.length === 0 && <div className="empty-plans">
        <span className="empty-icon" aria-hidden="true">＋</span>
        <h2>No plans yet</h2>
        <p>Create your first match plan. You can define the strategy, brief players, and review evidence in its own workspace.</p>
        <button className="primary-link" type="button" onClick={() => setDialogOpen(true)}>Create your first plan <span aria-hidden="true">↗</span></button>
      </div>}

      {plans.length > 0 && <div className="plans-grid">
        {plans.map((plan) => {
          const href = `/plans/${encodeURIComponent(plan.id)}`;
          return <article className="plan-card" key={plan.id}>
            <div className="plan-card-top"><span className={`plan-status${plan.approved ? " approved" : ""}`}>{plan.approved ? "APPROVED / LOCKED" : "DRAFT"}</span><span className="plan-game">GAME {plan.match.Game || "1"}</span></div>
            <Link href={href} className="plan-card-title"><h3>{planTitle(plan)}</h3><span aria-hidden="true">↗</span></Link>
            <p className="plan-card-meta">{[plan.match["Our team"], plan.match.Tournament, plan.match.Patch, plan.match.Side ? `${plan.match.Side} side` : ""].filter(Boolean).join(" · ") || "Match details not set"}</p>
            <div className="plan-card-counts"><span><strong>{count(plan, "Plays")}</strong> plays</span><span><strong>{count(plan, "Commitments")}</strong> commitments</span><span><strong>{count(plan, "Assignments")}</strong> assignments</span></div>
            <div className="plan-card-stages" aria-label="Plan workflow">
              {stages.map((stage) => <Link href={`${href}/${stage.slug}`} key={stage.slug} title={stage.description}>{stage.label}<span aria-hidden="true">→</span></Link>)}
            </div>
          </article>;
        })}
      </div>}

      {dialogOpen && <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setDialogOpen(false); }}>
        <section className="create-dialog" role="dialog" aria-modal="true" aria-labelledby="create-plan-title">
          <div className="dialog-heading"><div><p className="eyebrow">NEW MATCH WORKSPACE</p><h2 id="create-plan-title">Create a plan</h2></div><button className="icon-button" type="button" aria-label="Close dialog" onClick={() => setDialogOpen(false)}>×</button></div>
          <p className="dialog-description">Start with the match context. You can add or change details in the Plan workspace.</p>
          <form onSubmit={createPlan}>
            <div className="dialog-form-grid">
              <label>Our team<input autoFocus value={form["Our team"] ?? ""} onChange={(event) => change("Our team", event.target.value)} placeholder="Team name" /></label>
              <label>Opponent<input required value={form.Opponent ?? ""} onChange={(event) => change("Opponent", event.target.value)} placeholder="Opponent team" /></label>
              <label>Tournament<input value={form.Tournament ?? ""} onChange={(event) => change("Tournament", event.target.value)} placeholder="Tournament or series" /></label>
              <label>Patch<input value={form.Patch ?? ""} onChange={(event) => change("Patch", event.target.value)} placeholder="e.g. 16.1" /></label>
              <label>Game<select value={form.Game ?? "1"} onChange={(event) => change("Game", event.target.value)}>{[1, 2, 3, 4, 5].map((game) => <option key={game} value={game}>Game {game}</option>)}</select></label>
              <label>Format<select value={form.Format ?? "Best of 1"} onChange={(event) => change("Format", event.target.value)}>{["Best of 1", "Best of 3", "Best of 5"].map((format) => <option key={format}>{format}</option>)}</select></label>
              <label>Side<select value={form.Side ?? "Blue"} onChange={(event) => change("Side", event.target.value)}><option>Blue</option><option>Red</option></select></label>
              <label>Scheduled start<input type="datetime-local" value={form["Scheduled start"] ?? ""} onChange={(event) => change("Scheduled start", event.target.value)} /></label>
            </div>
            {(formError || error) && <p className="store-message" role="alert">{formError || error}</p>}
            <div className="dialog-actions"><button className="secondary-button" type="button" onClick={() => setDialogOpen(false)}>Cancel</button><button className="primary-link" type="submit" disabled={!state}>Create plan <span aria-hidden="true">↗</span></button></div>
          </form>
        </section>
      </div>}
    </div>
  );
}