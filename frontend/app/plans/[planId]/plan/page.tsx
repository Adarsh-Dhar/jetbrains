"use client";

import { useParams } from "next/navigation";
import WorkflowFrame from "../../../../components/WorkflowFrame";

export default function PlanWorkspaceRoute() {
  const { planId } = useParams<{ planId: string }>();
  return <WorkflowFrame planId={planId} tab="Plan" eyebrow="01 / DEFINE THE GAME" title="Plan" description="Define this match’s intent, plays, commitments, and player responsibilities." />;
}