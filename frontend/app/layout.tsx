import type { Metadata } from "next";
import type { ReactNode } from "react";
import AppShell from "../components/AppShell";
import PlanStoreScript from "../components/PlanStoreScript";
import "./globals.css";
import "./plans.css";

export const metadata: Metadata = {
  title: "PLAN//PROOF — Strategy Studio",
  description: "Plan the strategy, brief the team, and review match evidence in one local-first workspace.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body><PlanStoreScript /><AppShell>{children}</AppShell></body>
    </html>
  );
}