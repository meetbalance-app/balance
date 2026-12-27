import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";
import type { ChatMessage } from "@/lib/types";

export function useAssistantSuggestions() {
  return useQuery({
    queryKey: ["assistant", "suggestions"],
    queryFn: api.assistant.suggestions,
    staleTime: 1000 * 60 * 60,
  });
}

export function useAssistantStatus() {
  return useQuery({
    queryKey: ["assistant", "status"],
    queryFn: api.assistant.status,
  });
}

export function useAssistantChat() {
  return useMutation({
    mutationFn: ({
      messages,
      locale,
      conversationId,
    }: {
      messages: ChatMessage[];
      locale: string;
      conversationId?: string | null;
    }) => api.assistant.chat(messages, locale, conversationId),
  });
}

/** Returns the streaming chat function (stable reference). */
export function useAssistantChatStream() {
  return api.assistant.chatStream;
}

export function useAssistantAct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ kind, params }: { kind: string; params: Record<string, string | number> }) =>
      api.assistant.act(kind, params),
    onSuccess: (res) => {
      // A confirmed action mutates budgets/goals/rules/etc. — refresh the views
      // that render them so the effect shows immediately.
      if (!res.ok) return;
      qc.invalidateQueries({ queryKey: ["dashboard"] });
      qc.invalidateQueries({ queryKey: ["categories"] });
      qc.invalidateQueries({ queryKey: ["accounts"] });
      qc.invalidateQueries({ queryKey: ["rules"] });
      qc.invalidateQueries({ queryKey: ["system", "config"] });
      qc.invalidateQueries({ queryKey: ["budgets"] });
    },
  });
}

export function useAssistantTest() {
  return useMutation({ mutationFn: () => api.assistant.test() });
}

export function useAssistantModels() {
  return useMutation({
    mutationFn: ({ provider, apiKey }: { provider: string; apiKey?: string }) =>
      api.assistant.models(provider, apiKey),
  });
}

export function useAssistantConversations() {
  return useQuery({
    queryKey: ["assistant", "conversations"],
    queryFn: api.assistant.conversations,
  });
}

export function useDeleteConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.assistant.deleteConversation(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assistant", "conversations"] }),
  });
}

export function useAssistantDigest(period: "week" | "month" = "week") {
  // The language the digest is written in (#1799): the reader's, whatever country writes its dates.
  const locale = getActiveLanguageTag();
  return useQuery({
    queryKey: ["assistant", "digest", period, locale],
    queryFn: () => api.assistant.digest(period, locale),
    staleTime: 10 * 60_000,
  });
}

export function useAssistantMemory() {
  return useQuery({
    queryKey: ["assistant", "memory"],
    queryFn: api.assistant.memory,
  });
}

export function useAddMemory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (content: string) => api.assistant.addMemory(content),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assistant", "memory"] }),
  });
}

export function useUpdateMemory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, content }: { id: string; content: string }) =>
      api.assistant.updateMemory(id, content),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assistant", "memory"] }),
  });
}

export function useDeleteMemory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.assistant.deleteMemory(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["assistant", "memory"] }),
  });
}
