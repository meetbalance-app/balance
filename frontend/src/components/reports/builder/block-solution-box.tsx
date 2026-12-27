import type { BlockEmptyReason } from "./report-block-notice";

/**
 * THE ONE BOX FOR A CAUSE THAT HAS A WAY FORWARD — her §5 (an account not connected), §23 (excluded
 * by the report filter) and §26.6 (a source that no longer exists): a title, one sentence, one
 * control. Shared by the generic inspector and the sparkline's own, because the sparkline is the
 * block whose category can be deleted and it draws its panel apart (§30).
 *
 * `data-block-solution` carries the reason into the DOM, which is what a test asserts on.
 */
export function BlockSolutionBox({
  reason,
  title,
  body,
  action,
  href,
  run,
}: {
  reason: BlockEmptyReason;
  title: string;
  body: string;
  action: string;
  href?: string;
  run?: () => void;
}) {
  const controlClass =
    "mt-[9px] rounded-[9px] border border-border-strong bg-bg-surface px-[11px] py-1.5 text-[11.5px] font-semibold text-text-primary transition-colors hover:bg-ctl-bg-hover";
  return (
    <div
      data-block-solution={reason}
      className="mt-[14px] rounded-[9px] border border-border bg-bg-tint px-3 py-[11px]"
    >
      <p className="text-[11.5px] font-semibold text-text-primary">{title}</p>
      <p className="mt-[3px] text-[11.5px] leading-[1.5] text-text-muted">{body}</p>
      {href ? (
        <a href={href} className={`inline-block ${controlClass}`}>
          {action}
        </a>
      ) : run ? (
        <button type="button" onClick={run} className={controlClass}>
          {action}
        </button>
      ) : null}
    </div>
  );
}
