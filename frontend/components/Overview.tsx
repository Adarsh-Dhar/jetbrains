"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

type Plan = {
  match?: { Opponent?: string; Game?: string; Tournament?: string; Side?: string };
  approved?: { by?: string; at?: number } | null;
  l?: { Commitments?: Array<{ status?: string }> };
};

type SavedPlans = { plans?: Plan[]; cur?: number };

const stages = [
  { href: "/plan", number: "01", name: "Plan", text: "Build a clear strategy, tactical plays, and measurable commitments.", action: "Open the planner" },
  { href: "/implement", number: "02", name: "Implement", text: "Share an approved team briefing, then attach the completed match.", action: "Open implementation" },
  { href: "/proof", number: "03", name: "Proof", text: "Review match evidence, assess execution, and export an audit.", action: "Open the evidence" },
];

export default function Overview() {
  const [saved, setSaved] = useState<SavedPlans | null>(null);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem("planproof-v2");
      setSaved(raw ? JSON.parse(raw) as SavedPlans : { plans: [] });
    } catch {
      setSaved({ plans: [] });
    }
  }, []);

  const plans = saved?.plans ?? [];
  const approved = plans.filter((plan) => Boolean(plan.approved)).length;
  const commitments = plans.reduce((total, plan) => total + (plan.l?.Commitments?.filter((item) => item.status === "Accepted").length ?? 0), 0);
  const current = plans[saved?.cur ?? 0];

  return (
    <div className="overview-page">
      <section className="welcome-panel">
        <div className="welcome-copy">
          <p className="eyebrow">MATCH PREPARATION / EXECUTION / REVIEW</p>
          <h1>Make the plan.<br /><span>Prove the play.</span></h1>
          <p className="welcome-description">One focused workspace to turn a team strategy into an approved plan, a shared briefing, and an evidence-led review.</p>
          <Link className="primary-link" href="/plan">Start planning <span aria-hidden="true">↗</span></Link>
        </div>
        <div className="welcome-art" aria-hidden="true">
          <div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" />
          <div className="art-core"><span>STRATEGY</span><strong>→</strong><span>EXECUTION</span></div>
          <span className="art-label label-one">01 / INTENT</span><span className="art-label label-two">03 / EVIDENCE</span>
        </div>
        <div className="welcome-foot"><span>LOCAL-FIRST WORKSPACE</span><span>PLAN <i>→</i> IMPLEMENT <i>→</i> PROOF</span></div>
      </section>

      <section className="overview-section">
        <div className="section-heading"><div><p className="eyebrow">YOUR WORKSPACE</p><h2>At a glance</h2></div><Link className="text-link" href="/plan">Open workspace <span aria-hidden="true">↗</span></Link></div>
        <div className="stat-grid">
          <article className="stat-card"><span className="stat-label">SAVED MATCH PLANS</span><strong>{saved === null ? "—" : plans.length}</strong><span className="stat-note">Stored in this browser</span></article>
          <article className="stat-card"><span className="stat-label">APPROVED</span><strong>{saved === null ? "—" : approved}</strong><span className="stat-note">Version-locked plans</span></article>
          <article className="stat-card"><span className="stat-label">ACCEPTED COMMITMENTS</span><strong>{saved === null ? "—" : commitments}</strong><span className="stat-note">Across saved matches</span></article>
        </div>
      </section>

      <section className="overview-section workflow-section">
        <div className="section-heading"><div><p className="eyebrow">THE MATCH CYCLE</p><h2>From intent to evidence</h2></div><span className="section-aside">THREE STEPS, ONE SOURCE OF TRUTH</span></div>
        <div className="stage-grid">
          {stages.map((stage) => <Link className="stage-card" href={stage.href} key={stage.href}>
            <div className="stage-top"><span>{stage.number}</span><span aria-hidden="true">↗</span></div>
            <h3>{stage.name}</h3><p>{stage.text}</p><span className="stage-action">{stage.action} <span aria-hidden="true">→</span></span>
          </Link>)}
        </div>
      </section>

      {current && <section className="current-plan">
        <div><p className="eyebrow">PICK UP WHERE YOU LEFT OFF</p><h2>{current.match?.Opponent || "Untitled match"}<span>{current.match?.Game ? ` · Game ${current.match.Game}` : ""}</span></h2><p>{current.match?.Tournament || "Match plan"} {current.match?.Side ? ` · ${current.match.Side} side` : ""}</p></div>
        <span className={`plan-status${current.approved ? " approved" : ""}`}>{current.approved ? "APPROVED / LOCKED" : "DRAFT IN PROGRESS"}</span>
        <Link className="text-link" href="/plan">Continue plan <span aria-hidden="true">↗</span></Link>
      </section>}

      <p className="footnote">Match-V5 timelines provide sparse snapshots, not continuous telemetry. All audit conclusions retain their source and coverage limitations.</p>
    </div>
  );
}