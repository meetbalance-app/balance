/**
 * use-api.ts — central re-export barrel for all React Query hooks.
 *
 * Hooks are organised by domain in hooks/queries/*.ts for maintainability.
 * All imports through "@/hooks/use-api" continue to work unchanged.
 */
export * from "./queries/sync";
export * from "./queries/simplefin";
export * from "./queries/tasks";
export * from "./queries/assistant";
export * from "./queries/accounts";
export * from "./queries/transactions";
export * from "./queries/categories";
export * from "./queries/budgets";
export * from "./queries/counterparties";
export * from "./queries/questions";
export * from "./queries/tester";
export * from "./queries/waitlist";
export * from "./queries/insights";
export * from "./queries/rules";
export * from "./queries/dashboard";
export * from "./queries/system";
export * from "./queries/merchants";
export * from "./queries/investments";
export * from "./queries/assets";
export * from "./queries/milestones";
export * from "./queries/crypto";
export * from "./queries/apikeys";
export * from "./queries/passkeys";
export * from "./queries/sessions";
export * from "./queries/reports";
export * from "./queries/categorization";
export * from "./queries/notifications";
export * from "./queries/region";
