"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import AccountMenu from "./AccountMenu";
import accountStyles from "./AccountMenu.module.css";

const navigation = [
  { href: "/", label: "Overview", short: "OV" },
  { href: "/plans", label: "All plans", short: "PL" },
];

export default function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  if (pathname === "/signin") return <>{children}</>;
  const segments = pathname.split("/").filter(Boolean);
  const planId = segments[0] === "plans" && segments.length > 1 ? decodeURIComponent(segments[1]) : null;
  const planBase = planId ? `/plans/${planId}` : null;
  const activeStage = segments.length > 2 ? segments[2] : "";
  const currentLabel = activeStage ? activeStage[0].toUpperCase() + activeStage.slice(1) : planId ? "Plan details" : navigation.find((item) => item.href === pathname)?.label ?? "Overview";

  return (
    <div className="app-frame">
      <aside className="sidebar">
        <Link className="brand" href="/" aria-label="PLAN//PROOF overview">
          <span className="brand-mark">P<span>//</span>P</span>
          <span className="brand-copy">PLAN<span>//</span>PROOF<small>STRATEGY STUDIO</small></span>
        </Link>
        <div className="nav-caption">WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navigation.map((item) => {
            const active = item.href === "/plans" ? pathname === item.href || pathname.startsWith("/plans/") : pathname === item.href;
            return (
              <Link className={`side-link${active ? " active" : ""}`} href={item.href} key={item.href} aria-current={active ? "page" : undefined}>
                <span className="nav-index">{item.short}</span>
                <span>{item.label}</span>
                {active && <span className="active-dot" aria-hidden="true" />}
              </Link>
            );
          })}
        </nav>
        {planBase && <>
          <div className="nav-caption plan-nav-caption">CURRENT PLAN</div>
          <nav className="plan-side-nav" aria-label="Current plan navigation">
            <Link className={`side-link plan-parent-link${!activeStage ? " active" : ""}`} href={planBase} aria-current={!activeStage ? "page" : undefined}><span className="nav-index">↗</span><span>Plan details</span></Link>
            {[{ slug: "plan", label: "Define plan", short: "01" }, { slug: "implement", label: "Implement", short: "02" }, { slug: "proof", label: "Proof", short: "03" }].map((item) => {
              const active = activeStage === item.slug;
              return <Link className={`side-link plan-stage-link${active ? " active" : ""}`} href={`${planBase}/${item.slug}`} key={item.slug} aria-current={active ? "page" : undefined}><span className="nav-index">{item.short}</span><span>{item.label}</span>{active && <span className="active-dot" aria-hidden="true" />}</Link>;
            })}
          </nav>
        </>}
        <div className="sidebar-note">
          <span className="live-dot" />
          <div><strong>Local workspace</strong><small>Plans are stored on this device.</small></div>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div className="breadcrumb"><span>PLAN//PROOF</span><span className="crumb-slash">/</span>{currentLabel}</div>
          <div className={accountStyles.topbarActions}><AccountMenu /><div className="topbar-status"><span className="status-dot" /> THIS BROWSER</div></div>
        </header>
        <main className="page-content">{children}</main>
      </div>
    </div>
  );
}