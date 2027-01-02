"use client";

import { useParams } from "next/navigation";
import WorkflowFrame from "../../../../components/WorkflowFrame";

export default function ProofWorkspaceRoute() {
  const { planId } = useParams<{ planId: string }>();
  return <WorkflowFrame planId={planId} tab="Proof" eyebrow="03 / REVIEW THE EVIDENCE" title="Proof" description="Inspect match evidence, assess execution, and create the audit for this plan." />;
}