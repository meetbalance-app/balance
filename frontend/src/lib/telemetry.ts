export interface ApiRequestContext {
  method: string;
  path: string;
  status: number;
  requestId: string | null;
  at: string;
}

interface FrontendErrorTelemetryEvent {
  source: string;
  message: string;
  stack?: string;
  componentStack?: string;
  request?: ApiRequestContext | null;
  at: string;
}

let lastApiRequestContext: ApiRequestContext | null = null;

export function rememberApiRequestContext(context: ApiRequestContext): void {
  lastApiRequestContext = context;
}

export function reportFrontendError(
  error: unknown,
  {
    source,
    componentStack,
  }: {
    source: string;
    componentStack?: string;
  },
): void {
  const event: FrontendErrorTelemetryEvent = {
    source,
    message: error instanceof Error ? error.message : String(error),
    stack: error instanceof Error ? error.stack : undefined,
    componentStack,
    request: lastApiRequestContext,
    at: new Date().toISOString(),
  };

  console.error("[balance][frontend-error]", event);

  if (typeof window !== "undefined") {
    window.dispatchEvent(
      new CustomEvent<FrontendErrorTelemetryEvent>("balance:frontend-error", {
        detail: event,
      }),
    );
  }
}
