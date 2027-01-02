"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { usePlans } from "../lib/use-plans";
import { getPlanStore, type StrategyPlan } from "../lib/plan-store";

const title = (plan: StrategyPlan) => plan.match.Opponent?.trim() || "Untitled match";
const items = (plan: StrategyPlan, list: string) => plan.l[list]?.filter((item) => item.status !== "Rejected") ?? [];

export default function PlanDetailPage() {
  const params = useParams<{ planId: string }>();
  const router = useRouter();
  const { state, error, save } = usePlans();
  const planId = decodeURIComponent(params.planId || "");
  const plan = state ? getPlanStore().getPlan(state, planId) : null;

  function copyToNextGame() {
    if (!state || !plan) return;
    try {
      const store = getPlanStore();
      const copy = store.duplicatePlan(plan);
      copy.match.Game = String(Math.min(5, Number(copy.match.Game || 1) + 1));
      delete copy.match["Scheduled start"];
      delete copy.runs;
      copy.version = 1;
      copy.approved = null;
      copy.history = [];
      copy.l.Commitments?.forEach((commitment) => {
        if (commitment.status === "Accepted") commitment.status = "Unreviewed";
      });
      const next = store.addPlan(state, copy);
      if (save(next)) router.push(`/plans/${encodeURIComponent(copy.id)}`);
    } catch {
      // The collection hook displays local-storage errors and conflicts.
    }
  }

  if (state === null) return <p className="store-message" role={error ? "alert" : "status"}>{error || "Loading plan…"}</p>;
  if (!plan) return <section className="not-found-panel"><p className="eyebrow">PLAN NOT FOUND</p><h1>This plan isn’t on this device.</h1><p>Plan links use browser-local storage. Check that you opened the same browser and site where the plan was created.</p><Link className="primary-link" href="/plans">Back to all plans <span aria-hidden="true">↗</span></Link></section>;

  const base = `/plans/${encodeURIComponent(plan.id)}`;
  const intent = plan.one["Strategic intent"] || plan.brief || "Add your gameplan and strategic intent in Plan.";
  const stageLinks = [
    { href: `${base}/plan`, label: "01 / PLAN", title: "Define this plan", text: "Write the brief, shape the strategy, and approve the version your team will play." },
    { href: `${base}/implement`, label: "02 / IMPLEMENT", title: "Brief the team", text: "Review role briefings and connect the completed match to this plan." },
    { href: `${base}/proof`, label: "03 / PROOF", title: "Prove what happened", text: "Inspect evidence, assess execution, and produce an audit." },
  ];

  return <div className="plan-detail-page">
    <Link className="back-link" href="/plans">← All plans</Link>
    {error && <p className="store-message" role="alert">{error}</p>}
    <section className="plan-detail-hero">
      <div><p className="eyebrow">{plan.match.Tournament || "MATCH PLAN"} / GAME {plan.match.Game || "1"}</p><h1>{title(plan)}</h1><p className="page-description">{[plan.match["Our team"], plan.match.Patch && `Patch ${plan.match.Patch}`, plan.match.Side && `${plan.match.Side} side`, plan.match.Format].filter(Boolean).join(" · ") || "Match details not set"}</p></div>
      <div className="detail-actions"><span className={`plan-status${plan.approved ? " approved" : ""}`}>{plan.approved ? `LOCKED · VERSION ${plan.version || 1}` : "DRAFT IN PROGRESS"}</span><button className="secondary-button" type="button" onClick={copyToNextGame}>Copy to next game</button></div>
    </section>

    <section className="plan-intent-card"><p className="eyebrow">STRATEGIC INTENT</p><p>{intent}</p>{plan.approved && <small>Approved by {plan.approved.by || "coach"}{plan.approved.at ? ` · ${new Date(plan.approved.at).toLocaleDateString()}` : ""}</small>}</section>

    <div className="plan-detail-stats"><div><strong>{items(plan, "Plays").length}</strong><span>TACTICAL PLAYS</span></div><div><strong>{items(plan, "Commitments").length}</strong><span>COMMITMENTS</span></div><div><strong>{items(plan, "Assignments").length}</strong><span>ASSIGNMENTS</span></div><div><strong>{plan.runs?.[String(plan.version || 1)] ? "LINKED" : "—"}</strong><span>MATCH SESSION</span></div></div>

    <section className="plan-stages-section"><div className="plans-section-heading"><div><p className="eyebrow">THE MATCH CYCLE</p><h2>One plan, three stages</h2></div><span className="section-aside">ALL WORK STAYS WITH THIS MATCH</span></div>
      <div className="plan-stage-grid">{stageLinks.map((stage) => <Link className="plan-stage-card" href={stage.href} key={stage.href}><span>{stage.label}</span><h3>{stage.title}</h3><p>{stage.text}</p><strong>Open workspace <span aria-hidden="true">↗</span></strong></Link>)}</div>
    </section>

    <p className="footnote">This plan is saved in this browser’s local storage; it is not shared with other devices or team members.</p>
  </div>;
}