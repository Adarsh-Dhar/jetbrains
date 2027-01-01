"use client";

import { useParams } from "next/navigation";
import WorkflowFrame from "../../../../components/WorkflowFrame";

export default function ImplementWorkspaceRoute() {
  const { planId } = useParams<{ planId: string }>();
  return <WorkflowFrame planId={planId} tab="Implement" eyebrow="02 / PLAY THE PLAN" title="Implement" description="Review the role briefings and associate the completed match with this plan." />;
}