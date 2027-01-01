"use client";

import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

const routeTabs: Record<string, string> = {
  "/plan": "Plan",
  "/implement": "Implement",
  "/proof": "Proof",
};

export default function WorkflowFrame({ tab, eyebrow, title, description }: { tab: string; eyebrow: string; title: string; description: string }) {
  const pathname = usePathname();
  const frame = useRef<HTMLIFrameElement>(null);
  const [ready, setReady] = useState(false);

  const syncTab = useCallback((nextTab: string) => {
    frame.current?.contentWindow?.postMessage({ type: "planproof:route", tab: nextTab }, window.location.origin);
  }, []);

  useEffect(() => {
    if (ready) syncTab(routeTabs[pathname] ?? tab);
  }, [pathname, ready, syncTab, tab]);

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== frame.current?.contentWindow) return;
      if (event.data?.type === "planproof:navigate" && typeof event.data.tab === "string") {
        const nextPath = Object.entries(routeTabs).find(([, routeTab]) => routeTab === event.data.tab)?.[0];
        if (nextPath && nextPath !== pathname) window.history.pushState(null, "", nextPath);
      }
    };

    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [pathname]);

  return (
    <div className="workflow-page">
      <section className="page-heading">
        <div>
          <p className="eyebrow">{eyebrow}</p>
          <h1>{title}</h1>
          <p className="page-description">{description}</p>
        </div>
        <span className="route-chip"><span className="live-dot" /> WORKFLOW ACTIVE</span>
      </section>
      <section className="workflow-panel" aria-label={`${tab} workspace`}>
        <iframe
          className="workflow-frame"
          ref={frame}
          src="/workflow?embedded=1&tab=Plan"
          title="PLAN//PROOF plan, implementation, and evidence workspace"
          onLoad={() => setReady(true)}
        />
      </section>
    </div>
  );
}