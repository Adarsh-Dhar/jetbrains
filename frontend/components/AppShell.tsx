"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

const navigation = [
  { href: "/", label: "Overview", short: "OV" },
  { href: "/plan", label: "Plan", short: "01" },
  { href: "/implement", label: "Implement", short: "02" },
  { href: "/proof", label: "Proof", short: "03" },
];

export default function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();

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
            const active = pathname === item.href;
            return (
              <Link className={`side-link${active ? " active" : ""}`} href={item.href} key={item.href} aria-current={active ? "page" : undefined}>
                <span className="nav-index">{item.short}</span>
                <span>{item.label}</span>
                {active && <span className="active-dot" aria-hidden="true" />}
              </Link>
            );
          })}
        </nav>
        <div className="sidebar-note">
          <span className="live-dot" />
          <div><strong>Private by default</strong><small>Plans stay in this browser.</small></div>
        </div>
      </aside>
      <div className="main-column">
        <header className="topbar">
          <div className="breadcrumb"><span>WORKSPACE</span><span className="crumb-slash">/</span>{navigation.find((item) => item.href === pathname)?.label ?? "Overview"}</div>
          <div className="topbar-status"><span className="status-dot" /> LOCAL WORKSPACE</div>
        </header>
        <main className="page-content">{children}</main>
      </div>
    </div>
  );
}