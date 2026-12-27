import { notFound } from "next/navigation";
import { ReportTemplatePrint, type RenderTemplatePayload } from "./report-template-print";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Server-side fetch of the single-use render payload over loopback, authenticated with the
// machine API_TOKEN. The payload was computed + stashed by the backend; the headless browser
// never authenticates to the data API itself (no cookie). Consumed (deleted) on first read.
// On the demo frontend a render of the American household (#1822) reads the American backend,
// the one that parked it; every other server has the one backend.
async function fetchRenderPayload(
  sessionId: string,
  household: string | undefined,
): Promise<RenderTemplatePayload | null> {
  const american = household === "us" ? process.env.BACKEND_URL_US : undefined;
  const base =
    american ||
    (process.env.BACKEND_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000");
  const token = (process.env.API_TOKEN ?? "").trim();
  try {
    const res = await fetch(
      `${base}/api/v1/reports/render-sessions/${encodeURIComponent(sessionId)}`,
      { headers: token ? { authorization: `Bearer ${token}` } : {}, cache: "no-store" },
    );
    if (!res.ok) return null;
    return (await res.json()) as RenderTemplatePayload;
  } catch {
    return null;
  }
}

export default async function RenderReportTemplatePage({
  params,
  searchParams,
}: {
  // Next 15: dynamic route params are async.
  params: Promise<{ sessionId: string }>;
  searchParams: Promise<{ household?: string | string[] }>;
}) {
  const { sessionId } = await params;
  const { household } = await searchParams;
  const payload = await fetchRenderPayload(
    sessionId,
    typeof household === "string" ? household : undefined,
  );
  if (!payload) notFound();
  return <ReportTemplatePrint payload={payload} />;
}
