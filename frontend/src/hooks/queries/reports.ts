import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { ReportPreviewRequest } from "@/lib/types";

const REPORT_TEMPLATES_KEY = ["report-templates"] as const;
const REPORT_ARCHIVES_KEY = ["report-archives"] as const;
const REPORT_SUBSCRIPTIONS_KEY = ["report-subscriptions"] as const;

export function usePreviewReportTemplate() {
  return useMutation({
    mutationFn: (body: ReportPreviewRequest) => api.reports.preview(body),
  });
}

export function useReportTemplates() {
  return useQuery({
    queryKey: REPORT_TEMPLATES_KEY,
    queryFn: () => api.reports.listTemplates(),
  });
}

export function useCreateReportTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.reports.createTemplate,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: REPORT_TEMPLATES_KEY });
    },
  });
}

export function useUpdateReportTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      templateId,
      body,
    }: {
      templateId: string;
      body: Parameters<typeof api.reports.updateTemplate>[1];
    }) => api.reports.updateTemplate(templateId, body),
    onSuccess: (template) => {
      qc.invalidateQueries({ queryKey: REPORT_TEMPLATES_KEY });
      qc.invalidateQueries({ queryKey: ["report-template-versions", template.id] });
    },
  });
}

export function useDeleteReportTemplate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (templateId: string) => api.reports.deleteTemplate(templateId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: REPORT_TEMPLATES_KEY });
    },
  });
}

export function useReportTemplateVersions(templateId: string | null) {
  return useQuery({
    queryKey: ["report-template-versions", templateId],
    queryFn: () => api.reports.listTemplateVersions(templateId as string),
    enabled: !!templateId,
  });
}

export function useRestoreReportVersion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ templateId, versionNo }: { templateId: string; versionNo: number }) =>
      api.reports.restoreTemplateVersion(templateId, versionNo),
    onSuccess: (template) => {
      /* BOTH LISTS. The template list holds the config the canvas draws, and the version list just
         grew two entries — the state that was left and the state that came back. Invalidating only
         the first shows the restored report beside a version list that does not mention it. */
      qc.invalidateQueries({ queryKey: REPORT_TEMPLATES_KEY });
      qc.invalidateQueries({ queryKey: ["report-template-versions", template.id] });
    },
  });
}

export function useReportDrilldown() {
  return useMutation({
    mutationFn: api.reports.drilldown,
  });
}

export function useShareReportPdf() {
  return useMutation({
    mutationFn: api.reports.sharePdf,
  });
}

export function useReportArchives(page = 1, pageSize = 20, q = "") {
  return useQuery({
    queryKey: [...REPORT_ARCHIVES_KEY, page, pageSize, q],
    queryFn: () => api.reports.listArchives({ page, page_size: pageSize, ...(q ? { q } : {}) }),
  });
}

export function useReportSubscriptions() {
  return useQuery({
    queryKey: REPORT_SUBSCRIPTIONS_KEY,
    queryFn: () => api.reports.listSubscriptions(),
    staleTime: 15_000,
  });
}

export function useCreateReportSubscription() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.reports.createSubscription,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: REPORT_SUBSCRIPTIONS_KEY });
    },
  });
}

export function useUpdateReportSubscription() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      subscriptionId,
      body,
    }: {
      subscriptionId: string;
      body: Parameters<typeof api.reports.updateSubscription>[1];
    }) => api.reports.updateSubscription(subscriptionId, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: REPORT_SUBSCRIPTIONS_KEY });
    },
  });
}

export function useReportSubscriptionDispatches(subscriptionId: string | null) {
  return useQuery({
    queryKey: [...REPORT_SUBSCRIPTIONS_KEY, "dispatches", subscriptionId],
    queryFn: () => api.reports.listSubscriptionDispatches(subscriptionId!),
    enabled: Boolean(subscriptionId),
    staleTime: 15_000,
  });
}

export function useDownloadArchivePdf() {
  return useMutation({
    mutationFn: (archiveId: string) => api.reports.downloadArchivePdf(archiveId),
  });
}

export function useDeleteReportArchive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (archiveId: string) => api.reports.deleteArchive(archiveId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: REPORT_ARCHIVES_KEY });
    },
  });
}
