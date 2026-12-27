/**
 * A `bare` SECTION MUST DRAW THE INTRO BAND, and this is a gate because the failure is silent.
 *
 * `SectionCard` has two shapes on a topic route. The ordinary one draws the card itself and puts
 * `SettingsIntroBand` at its top; `bare` draws nothing at all, because the section is laying out
 * its own cards. Everything the shell hands down then depends on the section rendering the band
 * itself:
 *
 *   - the topic's explaining sentence lives in it (her panel 27), and
 *   - the band holds the host that `HandUpAction` portals the head's action into, so the Add
 *     button or the help mark a section hands up lands there.
 *
 * Neither failure says anything. There is no error, no fallback and no empty box — the sentence
 * and the action are simply absent, and the page looks deliberate. It happened on Notifications:
 * that section was made `bare` for her panel 14 and was the one topic of seventeen with no band,
 * found by measuring the running build rather than by anything failing.
 *
 * Reading the source rather than rendering is deliberate. Rendering seventeen sections means
 * seventeen sets of query mocks, and what is being asserted is a property of the FILE: if you
 * write `bare`, you owe a band. `SettingRows`'s `intro` prop draws one too, so either counts.
 */
import { describe, it, expect } from "vitest";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const HERE = join(process.cwd(), "src/components/settings");

/**
 * THE THREE WIDE TOPICS OWE NO BAND, and that is a property of the register rather than of the
 * file. A wide topic folds the sidebar away and keeps its explaining sentence above the table
 * (`settings-topic-page.tsx` hands the chrome `intro: null` for them), and its action host sits in
 * the page head rather than in a band — so `SettingsIntroBand` would render nothing there. A
 * section that draws one anyway is harmless; one that does not is correct, and this is the
 * difference between the two.
 *
 * Read off the two source files rather than imported, for the same reason the rest of this gate
 * reads source: importing the register pulls in a lazy component graph to answer a question about
 * text.
 */
function wideTopicFiles(): Set<string> {
  const registry = readFileSync(join(HERE, "registry.ts"), "utf8");
  const wide = new Set<string>();
  // `id: "x",` … `width: "wide",` inside one entry — the id is always the first line of an entry.
  for (const entry of registry.split(/\n\s*\{\s*\n/)) {
    const id = entry.match(/^\s*id:\s*"([^"]+)"/m)?.[1];
    if (id && /width:\s*"wide"/.test(entry)) wide.add(id);
  }
  const content = readFileSync(join(HERE, "topic-content.tsx"), "utf8");
  const files = new Set<string>();
  for (const id of wide) {
    // `"receipt-inbox": lazySection(() => import("./sections/receipt-inbox")` — quoted or bare key.
    const pattern = new RegExp(
      `"?${id}"?:\\s*lazySection\\([\\s\\S]{0,120}?import\\("\\.\\/([^"]+)"`,
    );
    const modulePath = content.match(pattern)?.[1];
    if (modulePath) files.add(join(HERE, `${modulePath}.tsx`));
  }
  return files;
}

/** Every file that could render a settings section: the sections folder and the three at the top. */
function sectionFiles(): string[] {
  const out: string[] = [];
  for (const name of readdirSync(join(HERE, "sections"))) {
    if (name.endsWith(".tsx") && !name.includes(".test.")) out.push(join(HERE, "sections", name));
  }
  for (const name of readdirSync(HERE)) {
    if (name.endsWith("-section.tsx") && !name.includes(".test.")) out.push(join(HERE, name));
  }
  return out;
}

describe("a bare section draws the intro band itself", () => {
  it("every narrow section that passes `bare` also renders a band", () => {
    const wide = wideTopicFiles();
    const offenders: string[] = [];
    for (const file of sectionFiles()) {
      if (wide.has(file)) continue;
      const src = readFileSync(file, "utf8");
      // `bare` as a JSX prop on its own line, which is how every call site writes it.
      const isBare = /^\s*bare$/m.test(src) || /<SectionCard\s+bare\b/.test(src);
      if (!isBare) continue;
      const drawsBand =
        src.includes("<SettingsIntroBand") || /<SettingRows[^>]*\bintro\b/.test(src);
      if (!drawsBand) offenders.push(file.replace(HERE, "settings"));
    }
    expect(
      offenders,
      `these sections are \`bare\` and draw no intro band, so their explaining sentence and the ` +
        `action the page head hands up both vanish without a word: ${offenders.join(", ")}`,
    ).toEqual([]);
  });

  it("finds the bare sections at all, so a green run means something", () => {
    /* THE ASSERTION ABOVE PASSES ON AN EMPTY SET, so it would also pass if the scan found no
       files, matched no `bare`, or looked in the wrong directory. This is the probe that says the
       measurement happened: several sections are bare today, and if that ever reaches zero this
       case fails and asks whether the scan broke or the shape genuinely changed. */
    const bare = sectionFiles().filter((f) => {
      const src = readFileSync(f, "utf8");
      return /^\s*bare$/m.test(src) || /<SectionCard\s+bare\b/.test(src);
    });
    expect(bare.length).toBeGreaterThanOrEqual(5);
  });

  it("finds the wide topics it exempts, so the exemption cannot swallow everything", () => {
    /* THE SECOND PROBE, and it guards the opposite failure from the one above. If the register
       parse ever returns an empty set the gate silently gets stricter (harmless); if it ever
       returned EVERY file the gate would pass on an empty set and say nothing. No wide topic is
       left since the three folded into the column (18–19 September 2026), so the exemption is
       empty and the gate above measures every bare section — which is the stricter, harmless
       direction. A topic that earns the spread again shows up here as a count of one. */
    const wide = wideTopicFiles();
    expect(wide.size).toBe(0);
  });
});
