import type { ReactElement } from "react";
import { render as rtlRender, type RenderOptions } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "@/lib/i18n/context";
import { UndoToastProvider } from "@/components/ui/undo-toast";

function AllProviders({ children }: { children: React.ReactNode }) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        {/* The undo bar is app-level (R14), so a component that OFFERS an undo has nowhere to
          put it without this — and a test rendering it bare would assert the absence of a
          control the app always has. */}
        <UndoToastProvider>{children}</UndoToastProvider>
      </I18nProvider>
    </QueryClientProvider>
  );
}

/**
 * Test-render die de I18nProvider en QueryClientProvider om de component wikkelt.
 */
export function renderWithI18n(ui: ReactElement, options?: Omit<RenderOptions, "wrapper">) {
  return rtlRender(ui, { wrapper: AllProviders, ...options });
}

export { screen, waitFor, fireEvent } from "@testing-library/react";
