"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { getPlanStore, type StrategyPlan } from "../lib/plan-store";
import { usePlans } from "../lib/use-plans";

const stageSlug: Record<string, string> = { Plan: "plan", Implement: "implement", Proof: "proof" };

export default function WorkflowFrame({ planId, tab, eyebrow, title, description }: { planId: string; tab: string; eyebrow: string; title: string; description: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const frame = useRef<HTMLIFrameElement>(null);
  const [ready, setReady] = useState(false);
  const { state, error } = usePlans();
  const plan: StrategyPlan | null = state ? getPlanStore().getPlan(state, planId) : null;
  const base = `/plans/${encodeURIComponent(planId)}`;

  const syncTab = useCallback((nextTab: string) => {
    frame.current?.contentWindow?.postMessage({ type: "planproof:route", tab: nextTab, planId }, window.location.origin);
  }, [planId]);

  useEffect(() => {
    if (ready) syncTab(tab);
  }, [pathname, ready, syncTab, tab]);

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== frame.current?.contentWindow) return;
      if (event.data?.type === "planproof:navigate" && typeof event.data.tab === "string") {
        const nextSlug = stageSlug[event.data.tab];
        if (nextSlug) router.push(`${base}/${nextSlug}`);
      }
    };

    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [base, pathname, router]);

  if (state === null) return <p className="store-message" role={error ? "alert" : "status"}>{error || "Loading plan…"}</p>;
  if (!plan) return <section className="not-found-panel"><p className="eyebrow">PLAN NOT FOUND</p><h1>This plan isn’t on this device.</h1><p>Unknown plan links never create or select a different plan. Return to the plan list and open a saved match from this browser.</p><Link className="primary-link" href="/plans">Back to all plans <span aria-hidden="true">↗</span></Link></section>;

  const stages = [
    { href: `${base}/plan`, label: "Plan", number: "01" },
    { href: `${base}/implement`, label: "Implement", number: "02" },
    { href: `${base}/proof`, label: "Proof", number: "03" },
  ];

  return (
    <div className="workflow-page">
      <section className="page-heading">
        <div>
          <Link className="back-link" href={base}>{plan.match.Opponent || "Untitled match"} · Game {plan.match.Game || "1"} <span aria-hidden="true">↗</span></Link>
          <p className="eyebrow">{eyebrow}</p>
          <h1>{title}</h1>
          <p className="page-description">{description}</p>
        </div>
        <span className={`plan-status${plan.approved ? " approved" : ""}`}>{plan.approved ? `VERSION ${plan.version || 1} LOCKED` : "DRAFT PLAN"}</span>
      </section>
      <nav className="plan-stage-nav" aria-label="Stages for this plan">
        {stages.map((stage) => <Link className={tab === stage.label ? "active" : ""} href={stage.href} key={stage.href} aria-current={tab === stage.label ? "page" : undefined}><span>{stage.number}</span>{stage.label}</Link>)}
      </nav>
      <section className="workflow-panel" aria-label={`${tab} workspace`}>
        <iframe
          className="workflow-frame"
          ref={frame}
          key={`${plan.id}-${tab}`}
          src={`/workflow?embedded=1&tab=${encodeURIComponent(tab)}&planId=${encodeURIComponent(plan.id)}`}
          title="PLAN//PROOF plan, implementation, and evidence workspace"
          onLoad={() => setReady(true)}
        />
      </section>
    </div>
  );
}