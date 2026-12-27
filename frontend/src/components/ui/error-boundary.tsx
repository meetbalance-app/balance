"use client";

import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { reportFrontendError } from "@/lib/telemetry";

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}

interface InnerProps extends Props {
  title: string;
  body: string;
}

interface State {
  hasError: boolean;
}

class ErrorBoundaryInner extends Component<InnerProps, State> {
  constructor(props: InnerProps) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    reportFrontendError(error, {
      source: "ErrorBoundary",
      componentStack: info.componentStack ?? undefined,
    });

    // In test runs, fail loudly so hidden runtime regressions are actionable.
    if (process.env.NODE_ENV === "test") {
      throw error;
    }
  }

  override render() {
    if (this.state.hasError) {
      return (
        this.props.fallback ?? (
          <div className="rounded-card border border-border bg-[color:rgb(var(--c-card-bg))] p-5 flex items-start gap-3">
            <div className="w-8 h-8 rounded-lg bg-danger-soft text-danger flex items-center justify-center flex-shrink-0">
              <AlertTriangle size={16} />
            </div>
            <div>
              <p className="text-sm font-semibold text-text-primary">{this.props.title}</p>
              <p className="text-caption text-text-muted mt-0.5">{this.props.body}</p>
            </div>
          </div>
        )
      );
    }
    return this.props.children;
  }
}

export function ErrorBoundary(props: Props) {
  const t = useT();
  return (
    <ErrorBoundaryInner {...props} title={t("common.loadError")} body={t("common.loadErrorBody")} />
  );
}
