"use client";

import { useEffect, useState } from "react";
import { Pencil, Search, Store, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  useMerchantStats,
  useMerchantSearch,
  usePatchMerchantAlias,
  useDeleteMerchantAlias,
  useCategories,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { CategoryPickerButton } from "@/components/dashboard/category-picker";
import { SectionCard, Toast } from "./section-card";
import { useSettingsTopicState } from "./settings-chrome";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { formatCount } from "@/lib/utils";
import { SettingsHelp } from "./settings-help";

// ── Winkels & diensten (Sprint I2) ───────────────────────────────────────────────

export function MerchantsSection() {
  const t = useT();
  /* A COMPOSED KEY NEEDS A FALLBACK THAT EXISTS, and the two below believed in one that did not.
     They passed `fallback:` inside `t()`'s VARIABLES object, where it is interpolated into
     `{fallback}` — a placeholder none of these strings contains — so it did nothing at all. A key
     `t()` cannot resolve comes back as the key itself (`context.tsx`), which is how
     `settings.merchants.sourceBadge_curated` reached the screen as forty characters of dotted
     path on 1,464 of 4,433 alias rows, and why the badge column measured 256px of a 912px row.

     The missing key is added; this is the belt. `tr` is the same three lines `system.tsx` and
     `notification-channels.tsx` already use, and it degrades a future unknown source or alias
     type to its raw value — one short word — instead of its path. */
  const tr = (key: string, fallback: string) => {
    const value = t(key as never);
    return value === key ? fallback : value;
  };
  const { data: cats } = useCategories();
  const { data, isLoading } = useMerchantStats();
  const patchAlias = usePatchMerchantAlias();
  const deleteAlias = useDeleteMerchantAlias();
  const confirm = useConfirm();

  const [searchQ, setSearchQ] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  // A REFUSED WRITE IS SAID (#1383). Since #1438 a change or delete the server refuses rejects,
  // but nothing here listened, so it still vanished — the select closed as if it had saved. Same
  // words and form as the rules screen.
  const [writeError, setWriteError] = useState<string | null>(null);
  const onWriteError = { onError: () => setWriteError(t("common.actionFailed")) };

  // Debounced search input so we don't fire a request on every keystroke
  const [debouncedQ, setDebouncedQ] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQ(searchQ), 350);
    return () => clearTimeout(timer);
  }, [searchQ]);

  const { data: searchResults, isFetching: searching } = useMerchantSearch(debouncedQ);

  /* THE TWO FIGURES MOVE UP — her panel 30, and they used to stand as a 11.5px paragraph above
     the search field. They say what the list is; that belongs on the topic's own line, not in
     the list's first row. */
  useSettingsTopicState(
    data
      ? {
          value: formatCount(data.total_merchants),
          line: t("settings.merchants.stateLearned", { learned: data.by_source["user"] ?? 0 }),
        }
      : null,
  );

  const sourceColor: Record<string, string> = {
    builtin: "bg-accent-soft text-accent",
    // Not violet: it was one of the two blues left in the light theme, and this badge is
    // the only thing that ever used it. The name is in the badge, so the colour only has
    // to separate — neutral does that without borrowing a meaning.
    places: "bg-income-soft text-income",
    user: "bg-warn-soft text-warn",
  };

  return (
    <SectionCard
      help={<SettingsHelp topic="merchants" />}
      icon={Store}
      title={t("settings.merchants.title")}
      description={t("settings.merchants.description")}
    >
      {isLoading ? (
        <div className="text-sm text-text-muted">{t("settings.loading")}</div>
      ) : data ? (
        <div className="space-y-[14px]">
          {/* ── Zoeken & bewerken ─────────────────────────────────────── */}
          <div className="space-y-2 border-t border-border-soft pt-[14px]">
            <div className="relative">
              <Search
                size={13}
                className="absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted pointer-events-none"
              />
              <input
                type="search"
                value={searchQ}
                onChange={(e) => setSearchQ(e.target.value)}
                placeholder={t("settings.merchants.searchPlaceholder")}
                className={cn(
                  "w-full rounded-input border border-border bg-bg-elevated py-1.5 pl-8 pr-3 text-[13px] text-text-primary placeholder:text-text-muted focus:border-brand focus:outline-none",
                  searching && "is-waiting",
                )}
              />
              {/* No spinner here either. This is not a button, so her `knop.laden` does not
                reach it — but "twee talen voor één wachttijd" does: a search that is running is
                the same wait, and a rotating disc is a shape that appears nowhere else in this
                product. The FIELD carries the shimmer on its own ground. */}
            </div>

            {debouncedQ.trim().length >= 2 && (
              <div className="max-h-72 overflow-y-auto rounded-input border border-border">
                {!searchResults || searchResults.length === 0 ? (
                  <p className="px-3 pb-[5px] pt-2 text-[10.5px] text-text-muted">
                    {t("settings.merchants.searchEmpty")}
                  </p>
                ) : (
                  <>
                    <p className="text-[10.5px] text-text-muted px-3 pt-2">
                      {/* A NUMBER, not a string. `t()` selects the plural on
                        `typeof vars.count === "number"`, so `String(...)` silenced
                        `searchCount_plural` — which exists — and ten hits read "10 result". */}
                      {t("settings.merchants.searchCount", { count: searchResults.length })}
                    </p>
                    {searchResults.map((row) => (
                      <div
                        key={row.alias_id}
                        className="flex items-center gap-2 border-b border-border-soft px-3 py-2 text-[11.5px] last:border-0 hover:bg-bg-elevated"
                      >
                        {/* Alias info */}
                        <div className="flex-1 min-w-0">
                          <span
                            className={cn(
                              "block truncate font-medium text-text-primary",
                              row.alias_type === "iban" && "font-mono",
                            )}
                          >
                            {row.search_string}
                          </span>
                          <span className="text-text-muted">{row.clean_name}</span>
                        </div>
                        {/* Badges */}
                        <div className="flex gap-1 shrink-0">
                          <span className="px-1.5 py-0.5 rounded-input text-[10.5px] bg-bg-elevated text-text-muted">
                            {tr(`settings.merchants.typeLabel_${row.alias_type}`, row.alias_type)}
                          </span>
                          <span
                            className={`px-1.5 py-0.5 rounded-input text-[10.5px] ${sourceColor[row.source] ?? "bg-bg-elevated text-text-muted"}`}
                          >
                            {tr(`settings.merchants.sourceBadge_${row.source}`, row.source)}
                          </span>
                        </div>
                        {/* Category edit */}
                        {editingId === row.alias_id ? (
                          /* HER 180px, AND IT HAS TO BE A BOX AROUND THE CONTROL. `cn()` in this
                            repo is a plain join, not a tailwind-merge, so `w-[180px]` passed to
                            `SelectTrigger` landed BESIDE the `w-full` in its own base class and
                            lost on stylesheet order. Measured on the running build, 18 September:
                            the trigger came out 748px wide and the name column next to it was
                            shrunk to 0 — the alias and the shop name simply vanished behind the
                            badges the moment you pressed the pencil. Her drawing measures 180x28
                            with the name block still at 514. The width lives on the box; the
                            trigger fills it, and nothing conflicts. */
                          <div className="w-[180px] shrink-0 [&>button]:h-8">
                            {/* HER C2 (#1388). The "-" that led the old list was an answer, not
                              an absence: this merchant keeps no default. It is the picker's own
                              row above the list now, offered once a category is set. A refused
                              change says so under the list (#1383). */}
                            <CategoryPickerButton
                              categories={cats ?? []}
                              value={row.category_id || ""}
                              onChange={(id) => {
                                setWriteError(null);
                                patchAlias.mutate(
                                  { aliasId: row.alias_id, categoryId: id },
                                  onWriteError,
                                );
                                setEditingId(null);
                              }}
                              placeholder={t("categorize.pickerNoCategory")}
                              noneLabel={t("categorize.pickerNoCategory")}
                              className="flex h-8 w-full items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-2 text-[11.5px] text-text-primary outline-none transition-colors hover:border-border-strong focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
                            />
                          </div>
                        ) : (
                          <button
                            title={t("settings.merchants.editCategory")}
                            onClick={() => setEditingId(row.alias_id)}
                            className="inline-flex h-6 w-6 items-center justify-center rounded-round hover:bg-bg-elevated text-text-muted hover:text-text-primary"
                            aria-label={t("settings.merchants.editCategory")}
                          >
                            {/* Her house rule C of 17 September: an icon button is round and 1:1 —
                              round is the shape of the button itself, not of a pill. */}
                            <Pencil size={11} />
                          </button>
                        )}
                        {/* Delete button */}
                        {/* R14, and this one keeps a dialog: there is NO create-alias endpoint,
                          so nothing here can put the row back. Worse, deleting the last alias
                          of a merchant deletes the MERCHANT row with it — clean_name, category,
                          website, country, wikidata/osm ids — and the search read model never
                          returns most of those, so even a hand-built rollback would restore a
                          hollow merchant. That is exactly the case the rule reserves a dialog
                          for, so the message names what goes. */}
                        <button
                          title={t("settings.merchants.deleteAlias")}
                          onClick={async () => {
                            const ok = await confirm({
                              title: t("settings.merchants.deleteConfirm"),
                              message: t("settings.merchants.deleteAliasWarning", {
                                alias: row.search_string,
                                merchant: row.clean_name,
                              }),
                              confirmLabel: t("common.delete"),
                              tone: "danger",
                            });
                            if (!ok) return;
                            setWriteError(null);
                            deleteAlias.mutate(row.alias_id, onWriteError);
                          }}
                          className="inline-flex h-6 w-6 items-center justify-center rounded-round hover:bg-bg-elevated text-text-muted hover:text-danger"
                          aria-label={t("settings.merchants.deleteAlias")}
                        >
                          {/* Rule C: an icon button is round and 1:1. */}
                          <Trash2 size={11} />
                        </button>
                      </div>
                    ))}
                  </>
                )}
              </div>
            )}
            {writeError ? <Toast kind="error">{writeError}</Toast> : null}
          </div>

          {/* THE CREDIT the fixture travels with (backend/data/NOTICE-places.md): the two sources
              of the shipped merchant names. It stood inside a "Database maintenance" disclosure
              with the OSM seed and the Wikidata enrichment buttons; both are gone (21 September
              2026 — the places fixture loads at start and carries the website itself), and a
              disclosure around one credit line is a drawer with nothing in it. */}
          <p className="border-t border-border-soft pt-[14px] text-[10.5px] leading-[1.45] text-text-muted">
            {t("settings.merchants.placesAttribution")}
          </p>
        </div>
      ) : null}
    </SectionCard>
  );
}
