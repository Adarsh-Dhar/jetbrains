"use client";

import Link from "next/link";
import { usePlans } from "../lib/use-plans";

const stages = [
  { slug: "plan", number: "01", name: "Plan", text: "Write the coaching brief, build tactical plays and commitments, then review and lock the version.", action: "Define this plan" },
  { slug: "implement", number: "02", name: "Implement", text: "Review role briefings and associate the completed match with the exact plan version.", action: "Brief the team" },
  { slug: "proof", number: "03", name: "Proof", text: "Inspect the available data, assess tactical execution and export an evidence-led report.", action: "Review evidence" },
];

export default function Overview() {
  const { state: saved, error } = usePlans();

  const plans = saved?.plans ?? [];
  const approved = plans.filter((plan) => Boolean(plan.approved)).length;
  const commitments = plans.reduce((total, plan) => total + (plan.l?.Commitments?.filter((item) => item.status === "Accepted").length ?? 0), 0);
  const current = plans[saved?.cur ?? 0];
  const currentBase = current?.id ? `/plans/${encodeURIComponent(current.id)}` : "/plans";

  return (
    <div className="overview-page">
      <section className="welcome-panel">
        <div className="welcome-copy">
          <p className="eyebrow">MATCH PREPARATION / EXECUTION / REVIEW</p>
          <h1>Make the plan.<br /><span>Prove the play.</span></h1>
          <p className="welcome-description">Create a separate workspace for every match. Keep the strategy, team briefing, match evidence, and analyst review connected from the first draft to the final report.</p>
          <div className="welcome-actions"><Link className="primary-link" href="/plans">Open all plans <span aria-hidden="true">↗</span></Link><Link className="secondary-button" href="#workflow-explanation">How it works</Link></div>
        </div>
        <div className="welcome-art" aria-hidden="true">
          <div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" />
          <div className="art-core"><span>STRATEGY</span><strong>→</strong><span>EXECUTION</span></div>
          <span className="art-label label-one">01 / INTENT</span><span className="art-label label-two">03 / EVIDENCE</span>
        </div>
        <div className="welcome-foot"><span>LOCAL-FIRST WORKSPACE</span><span>PLAN <i>→</i> IMPLEMENT <i>→</i> PROOF</span></div>
      </section>

      <section className="overview-section">
        <div className="section-heading"><div><p className="eyebrow">YOUR WORKSPACE</p><h2>At a glance</h2></div><Link className="text-link" href="/plans">View all plans <span aria-hidden="true">↗</span></Link></div>
        <div className="stat-grid">
          <article className="stat-card"><span className="stat-label">MATCH PLANS</span><strong>{saved === null ? "—" : plans.length}</strong><span className="stat-note">Each match has its own workspace</span></article>
          <article className="stat-card"><span className="stat-label">APPROVED</span><strong>{saved === null ? "—" : approved}</strong><span className="stat-note">Version-locked plans</span></article>
          <article className="stat-card"><span className="stat-label">ACCEPTED COMMITMENTS</span><strong>{saved === null ? "—" : commitments}</strong><span className="stat-note">Across saved matches</span></article>
        </div>
        {error && <p className="store-message" role="alert">{error}</p>}
      </section>

      <section className="overview-section workflow-section" id="workflow-explanation">
        <div className="section-heading"><div><p className="eyebrow">HOW PLAN//PROOF WORKS</p><h2>From intent to evidence</h2></div><span className="section-aside">A MATCH-BASED WORKSPACE</span></div>
        <div className="stage-grid">
          {stages.map((stage) => <Link className="stage-card" href={current ? `${currentBase}/${stage.slug}` : "/plans"} key={stage.slug}>
            <div className="stage-top"><span>{stage.number}</span><span aria-hidden="true">↗</span></div>
            <h3>{stage.name}</h3><p>{stage.text}</p><span className="stage-action">{stage.action} <span aria-hidden="true">→</span></span>
          </Link>)}
        </div>
      </section>

      {current && <section className="current-plan">
        <div><p className="eyebrow">PICK UP WHERE YOU LEFT OFF</p><h2>{current.match?.Opponent || "Untitled match"}<span>{current.match?.Game ? ` · Game ${current.match.Game}` : ""}</span></h2><p>{current.match?.Tournament || "Match plan"} {current.match?.Side ? ` · ${current.match.Side} side` : ""}</p></div>
        <span className={`plan-status${current.approved ? " approved" : ""}`}>{current.approved ? "APPROVED / LOCKED" : "DRAFT IN PROGRESS"}</span>
        <Link className="text-link" href={currentBase}>Open match workspace <span aria-hidden="true">↗</span></Link>
      </section>}

      {!current && saved && <section className="current-plan no-current-plan"><div><p className="eyebrow">GET STARTED</p><h2>Create a plan for your next match</h2><p>The plan list keeps every match separate and gives each one dedicated Plan, Implement and Proof pages.</p></div><Link className="text-link" href="/plans">Go to plans <span aria-hidden="true">↗</span></Link></section>}

      <section className="workspace-explainer"><div><p className="eyebrow">YOUR PLAN, YOUR DEVICE</p><h2>Local-first by design</h2><p>Plans are stored in this browser, not shared across accounts or devices. Use the workflow’s backup and restore controls to move plans. Match evidence can be limited: Match-V5 positions are sparse snapshots, not continuous telemetry.</p></div><Link className="text-link" href="/plans">Manage plans <span aria-hidden="true">↗</span></Link></section>
      <p className="footnote">PLAN//PROOF helps prepare, communicate, and review a strategy. It does not direct players during live gameplay.</p>
    </div>
  );
}