import Script from "next/script";

export default function PlanStoreScript() {
  return <Script src="/plan-store.js" strategy="beforeInteractive" />;
}