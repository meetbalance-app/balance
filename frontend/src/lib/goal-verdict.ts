/**
 * One verdict for a savings goal, because two screens had two different sets of states (#533).
 *
 * `on_track` is `true | false | null` and null means the pace could not be measured. But there is
 * a FOURTH answer the field cannot carry: a goal that is finished. The desktop card tests that
 * first — a goal at or past its target says Reached, whatever the pace says — and the phone never
 * did, so a full ring sat beside "On track": a sentence about a future that has already arrived.
 *
 * The order is the whole content of this function. Completion beats every pace verdict, including
 * the unknown one: a goal that is finished does not need a pace to be measurable.
 */
export type GoalVerdict = "reached" | "behind" | "unknown" | "on-track";

export function goalVerdict(
  progress: number | null | undefined,
  onTrack: boolean | null | undefined,
): GoalVerdict {
  // `progress` is a fraction (0.42), not a percentage. At or past 1 the goal is reached — and
  // unlike a BUDGET, where exactly 100% is spent rather than overspent (#459, #532), exactly
  // 100% of a savings target IS the target met.
  if (progress != null && progress >= 1) return "reached";
  if (onTrack === false) return "behind";
  if (onTrack == null) return "unknown";
  return "on-track";
}
