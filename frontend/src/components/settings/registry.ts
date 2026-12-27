import { simplefinOffered } from "@/lib/simplefin-offered";
import type { BankRoute } from "@/lib/types";
import {
  BellRing,
  Bell,
  BrainCircuit,
  CalendarClock,
  Database,
  FileText,
  Globe,
  Key,
  KeyRound,
  Landmark,
  Link2,
  LockKeyhole,
  MapPin,
  MonitorSmartphone,
  Network,
  Receipt,
  Server,
  Sparkles,
  Store,
  Tags,
  TerminalSquare,
  Workflow,
  type LucideIcon,
} from "lucide-react";

/**
 * The one register the settings sidebar AND the topic routes render from, so the two cannot
 * drift apart. It replaces the hand-written `NAV_ITEMS` and the fixed list of `<DemoLocked>`
 * blocks that used to sit in `settings-page.tsx`.
 *
 * Three drifts existed before this file and are closed by it: `trusted-proxies` rendered
 * without a menu entry, the initial active id was `"eb"` (an id nothing answers to — it is
 * `enable-banking`), and `#investments` was a deep link with no menu entry of its own.
 *
 * This module is deliberately DATA ONLY — no React, no component imports. `generateStaticParams`
 * runs it on the server and the sidebar runs it on the client; pulling twenty section components
 * in here would put all twenty in every route's bundle. The id -> component map lives beside the
 * route, typed `Record<SettingsTopicId, ...>`, so a topic without a component (or a component
 * without a topic) is a type error and fails the build. That is the gate.
 */
export type SettingsGroupId =
  "connections" | "wealth" | "categorization" | "notifications" | "security" | "engine";

export type SettingsTopic = {
  /** Route segment under /settings, and the hash the old single-page anchors used. */
  id: string;
  group: SettingsGroupId;
  icon: LucideIcon;
  /** Sidebar label and page title — one key, so they cannot say different things. */
  labelKey: string;
  /**
   * There is no `pageTitleKey` here, and there is no nesting either.
   *
   * The page title went first: one topic used to carry a title that was not its menu label, and
   * her answer of 22 September 2026 abolished it — *"Twee namen voor één pagina is een gebrek,
   * ook als de tweede mooier is."* The warmth that title carried moved into the sentence under
   * it, which is where a sentence is allowed to be one.
   *
   * Nesting went the same day, one decision later. Her answer hung Rules under Filing as an
   * indented leaf; the owner overruled it the same evening — Rules is a menu item like the other
   * three, at the top level. So the sidebar draws one flat list per group again, and this register
   * carries no parent column: a field that no topic uses is a field the next reader has to rule
   * out. The group still reads as three subjects plus Rules, which is what it is.
   */
  /** The single sentence under the page title. */
  descKey: string;
  /**
   * Content width. Every topic sits in the 964px column beside the sidebar since 19 September
   * 2026 — Categories, Rules and Receipts used to fold it away for the full spread, and the
   * owner ruled one width for all twenty. "wide" stays a valid value for a topic that earns it.
   */
  width: "column" | "wide";
  /**
   * Blurred behind the demo notice on the demo instance. Carried per topic rather than per
   * group on purpose: splitting the three tab wrappers moved `salary-cycle` out of the `sync`
   * block and `integrations` out of the `system` block, and both inherited their lock from the
   * wrapper. Without this flag the split would quietly unlock them.
   */
  demoLocked: boolean;
  /** Counter shown after the label in the sidebar. */
  badge?: "receipts-unmatched";
  /**
   * The i18n subtree(s) this topic's own surface renders, so the sidebar search can reach the
   * words INSIDE a topic rather than only its name. Her ruling of 17 September 2026: filtering
   * twenty names does not answer the question the field asks — "IBAN" should find Rules and
   * "quiet hours" should find Channels. The register makes it cheap, because the labels already
   * hang off it.
   */
  searchNamespaces: string[];
  /**
   * Shown only where this bank route is offered (#1795). SimpleFIN Bridge reaches banks in the
   * US and Canada; whether it is offered here is the one function `simplefinOffered` answers,
   * and the sidebar leaves the topic out when it says no.
   */
  offeredOnly?: "simplefin";
  /**
   * Not on a Balance Cloud tenant (#2208): the topic is the operator's machine — the proxy in
   * front of it — which the hosting side runs there, and whose save answers 403.
   */
  selfHostOnly?: true;
  /**
   * The word space of this topic's state line, where a figure meets its word. Her answer of 6
   * October 2026 to #2128 (#2185): "35% schuld" on Assets and debts gets 0.1em, on that line only
   * and without a token, because the font's own space is 0.20em, 2.0px at the line's 11.5px.
   */
  stateWordSpacing?: "0.1em";
};

/** Sidebar group order and their labels. The groups are named after what the reader wants. */
export const SETTINGS_GROUPS: { id: SettingsGroupId; labelKey: string }[] = [
  { id: "connections", labelKey: "settings.navGroupConnections" },
  { id: "wealth", labelKey: "settings.navGroupWealth" },
  { id: "categorization", labelKey: "settings.navGroupCategorization" },
  { id: "notifications", labelKey: "settings.navGroupNotifications" },
  { id: "security", labelKey: "settings.navGroupSecurity" },
  // Its own key rather than `common.advanced`: that one also labels the "Advanced" disclosure
  // inside Sync & matching, and the group heading and that disclosure are not the same words.
  { id: "engine", labelKey: "settings.navGroupEngine" },
];

const SETTINGS_TOPICS = [
  // Where my money comes from
  {
    id: "enable-banking",
    group: "connections",
    icon: KeyRound,
    labelKey: "settings.eb.title",
    descKey: "settings.eb.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settings.eb"],
  },
  {
    /* THE BANK CONNECTION FOR THE US AND CANADA (#1795), beside Enable Banking's: the reader's own
       SimpleFIN Bridge subscription and setup token. */
    id: "simplefin",
    group: "connections",
    icon: Link2,
    labelKey: "settings.simplefin.title",
    descKey: "settings.simplefin.description",
    width: "column",
    // The demo has no bank surface (#1117): every SimpleFIN route answers 404 there.
    demoLocked: true,
    searchNamespaces: ["settings.simplefin"],
    offeredOnly: "simplefin",
  },
  {
    id: "sync",
    group: "connections",
    icon: Workflow,
    labelKey: "settings.sync.title",
    descKey: "settings.sync.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settings.sync"],
  },
  {
    /* A RECEIPT IS MATERIAL YOU HAND IN, not a way Balance reads — her answer of 22 September
       2026, and that is the only line on which this group and the categorisation group can be
       told apart. The route is unchanged; the name is the one word the sidebar and the page both
       use now. */
    id: "receipt-inbox",
    group: "connections",
    icon: Receipt,
    labelKey: "settingsReceipt.sectionTitle",
    descKey: "settingsReceipt.sectionDescription",
    /* One line per receipt, one open — her 1a/1b of 18 September; 964 is plenty. */
    width: "column",
    demoLocked: false,
    searchNamespaces: ["settingsReceipt"],
    badge: "receipts-unmatched",
  },
  {
    id: "salary-cycle",
    group: "connections",
    icon: CalendarClock,
    labelKey: "settings.salary.title",
    descKey: "settings.salary.explainer",
    width: "column",
    // Rendered inside the `sync` block before this register existed, and locked by it.
    demoLocked: true,
    searchNamespaces: ["settings.salary"],
  },

  // What I own
  {
    /* THE INVESTMENTS STAND HERE TOO, in the one list with the assets and the debts — the owner,
       30 September and 1 October 2026 (#1820). Investments was a topic of its own beside this
       one, and real estate could be entered on both; it is one page with one list now, so a
       reader who searches for an ETF or a pension lands here, and an old `#investments` address
       lands at that list (`placeForLegacyAnchor`). */
    id: "assets",
    group: "wealth",
    icon: Landmark,
    labelKey: "settings.assets.title",
    descKey: "settings.assets.description",
    width: "column",
    demoLocked: false,
    searchNamespaces: ["settings.assets", "settings.investments", "common.investmentType"],
    stateWordSpacing: "0.1em",
  },
  {
    id: "crypto",
    group: "wealth",
    icon: Database,
    labelKey: "settings.crypto.title",
    descKey: "settings.crypto.description",
    width: "column",
    // Locked in the demo since #1636: every route under it that reaches outside answers 404 there.
    demoLocked: true,
    searchNamespaces: ["settings.crypto"],
  },

  // How Balance reads my spending
  {
    id: "categorization",
    group: "categorization",
    icon: BrainCircuit,
    labelKey: "settingsGovernance.navTitle",
    descKey: "settingsGovernance.description",
    width: "column",
    demoLocked: false,
    searchNamespaces: ["settingsGovernance"],
  },
  {
    id: "rules",
    group: "categorization",
    icon: TerminalSquare,
    labelKey: "settings.rules.title",
    descKey: "settings.rules.description",
    /* The column too — the owner, 19 September 2026: a normal topic, not a full screen. Her
       drawing kept the spread for the pattern's sake; the longest pattern in the fixture is
       312px in mono and the column leaves the pattern 570. */
    width: "column",
    demoLocked: false,
    searchNamespaces: ["settings.rules"],
  },
  {
    id: "categories",
    group: "categorization",
    icon: Tags,
    labelKey: "settings.categories.title",
    descKey: "settings.categories.description",
    /* 640px of heads and chips — her 1a of 18 September; the sidebar stays. */
    width: "column",
    demoLocked: false,
    searchNamespaces: ["settings.categories"],
  },
  {
    id: "merchants",
    group: "categorization",
    icon: Store,
    labelKey: "settings.merchants.navTitle",
    descKey: "settings.merchants.description",
    width: "column",
    demoLocked: false,
    searchNamespaces: ["settings.merchants"],
  },

  // When Balance interrupts me
  {
    id: "notifications",
    group: "notifications",
    icon: Bell,
    labelKey: "settings.notifMatrix.title",
    descKey: "settings.notifMatrix.desc",
    width: "column",
    // Locked in the demo since #1636: every route under it that reaches outside answers 404 there.
    demoLocked: true,
    searchNamespaces: ["settings.notifMatrix"],
  },
  {
    id: "notification-channels",
    group: "notifications",
    icon: BellRing,
    labelKey: "settings.notifications.title",
    descKey: "settings.notifications.description",
    width: "column",
    // Locked in the demo since #1636: every route under it that reaches outside answers 404 there.
    demoLocked: true,
    searchNamespaces: ["settings.notifications"],
  },

  // Who can get in
  {
    id: "app-lock",
    group: "security",
    icon: LockKeyhole,
    labelKey: "settingsAppLock.title",
    descKey: "settingsAppLock.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settingsAppLock"],
  },
  {
    id: "api-keys",
    group: "security",
    icon: Key,
    labelKey: "settings.apiKeys.title",
    descKey: "settings.apiKeys.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settings.apiKeys"],
  },
  /* THE TWENTY-FIRST (#1087): her ruling of 20 September 2026 — the day a devices list exists it
     gets a security panel in the settings, "sign out everywhere" moves there from the account
     menu, and the menu keeps a route to it. */
  {
    id: "sessions",
    group: "security",
    icon: MonitorSmartphone,
    labelKey: "settingsSessions.title",
    descKey: "settingsSessions.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settingsSessions"],
  },

  // Under the bonnet
  {
    id: "assistant",
    group: "engine",
    icon: Sparkles,
    labelKey: "settings.assistant.title",
    descKey: "settings.assistant.explainer",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settings.assistant"],
  },
  /* WHERE THE INSTALLATION IS (#1799): its country and time zone, chosen at the first start. Under
     the bonnet with the machine, since it is the installation's and not the reader's; the language
     is the reader's and stays in the header. */
  {
    id: "region",
    group: "engine",
    icon: MapPin,
    labelKey: "settings.region.title",
    descKey: "settings.region.description",
    width: "column",
    // The demo's country is its household's; a visitor does not move it.
    demoLocked: true,
    searchNamespaces: ["settings.region"],
  },
  {
    id: "system",
    group: "engine",
    icon: Server,
    labelKey: "settings.system.title",
    descKey: "settings.system.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settings.system", "settings.fx"],
  },
  {
    id: "integrations",
    group: "engine",
    icon: Globe,
    labelKey: "settingsIntegrations.title",
    descKey: "settingsIntegrations.description",
    width: "column",
    // Rendered as the second tab of the `system` block before this register existed.
    demoLocked: true,
    searchNamespaces: ["settingsIntegrations"],
  },
  {
    /* UNDER THE BONNET, not with the bank connections — the owner's ruling of 17 September 2026.
       Her panel 5 draws it under "Where my money comes from", which is where it had always sat,
       and the reason it does not belong there is what the topic actually is: a reverse proxy is
       not a source of money, it is a piece of the machine in front of the app. The group it
       leaves is about where transactions come from; the group it joins is about the machine. */
    id: "trusted-proxies",
    group: "engine",
    icon: Network,
    labelKey: "settings.trustedProxies.title",
    descKey: "settings.trustedProxies.description",
    width: "column",
    demoLocked: true,
    selfHostOnly: true,
    searchNamespaces: ["settings.trustedProxies"],
  },
  {
    id: "logs",
    group: "engine",
    icon: FileText,
    labelKey: "settings.logs.title",
    descKey: "settings.logs.description",
    width: "column",
    demoLocked: true,
    searchNamespaces: ["settings.logs"],
  },
] as const satisfies readonly SettingsTopic[];

export type SettingsTopicId = (typeof SETTINGS_TOPICS)[number]["id"];

/**
 * The twenty topics, widened to `SettingsTopic`. The array above is `as const` so the id union
 * above is exact — which is what makes the component map a build gate — but that also narrows
 * each entry to its own literal shape, so an entry that carries no `badge` has no such property
 * to read. Anything iterating the register uses this view; anything deriving a type uses the
 * const one.
 */
export const SETTINGS_TOPIC_LIST: readonly SettingsTopic[] = SETTINGS_TOPICS;

/** The topic a bare /settings lands on. */
export const DEFAULT_SETTINGS_TOPIC: SettingsTopicId = "enable-banking";

/** Whether a topic is offered on this installation (`offeredOnly`), given its bank route (#1799),
 *  and not on a cloud tenant when it is the operator's (`selfHostOnly`, #2208). */
export function isTopicOffered(
  topic: SettingsTopic,
  route: BankRoute,
  deployment?: "selfhost" | "cloud",
): boolean {
  if (topic.selfHostOnly && deployment === "cloud") return false;
  return topic.offeredOnly !== "simplefin" || simplefinOffered(route);
}

export function findSettingsTopic(id: string): SettingsTopic | undefined {
  return SETTINGS_TOPICS.find((topic) => topic.id === id);
}

/** @internal Test seam (#1560): the test pins the guard against the registry's ids. */
export function isSettingsTopicId(id: string): id is SettingsTopicId {
  return SETTINGS_TOPICS.some((topic) => topic.id === id);
}

/**
 * Where each topic is documented: the help page, and the section written for that screen.
 *
 * NOT A JUDGEMENT — A READ. `scripts/check_help_surfaces.py` owns the convention: every settings
 * surface carries a `{#setting-<key>}` heading somewhere in the corpus, the key is the topic's own
 * i18n namespace, and `--list` prints which page holds each one. This table is that output, typed.
 * The gate fails when a surface loses its section, so the pairs below cannot rot silently.
 *
 * WHY EVERY TOPIC AND NOT FOUR. Four carried a mark before 18 September 2026 and the other sixteen
 * carried none, although a section had been written for all twenty — so nineteen screens out of
 * twenty were reachable only from the help index, which asks the reader to already know that an
 * answer exists and roughly what it is called. One of the four opened the wrong article outright
 * (Sync & matching pointed at "When Balance shows an error") and three landed at the top of a long
 * page rather than on their own section. The owner's report: *"Veel help links verwijzen naar niet
 * bestaande of verkeerde help artikelen, in ieder geval onder settings."*
 *
 * Data, not React, like the rest of this module — `settings-help.tsx` is the component that reads
 * it, so the twenty section files name a topic rather than repeating a page and an anchor.
 */
export const SETTINGS_TOPIC_HELP: Record<SettingsTopicId, { page: string; section: string }> = {
  "enable-banking": { page: "errors", section: "setting-eb" },
  simplefin: { page: "simplefin", section: "setting-simplefin" },
  sync: { page: "banks-and-consent", section: "setting-sync" },
  "salary-cycle": { page: "safe-to-spend", section: "setting-salary" },
  assets: { page: "property-and-debt", section: "setting-assets" },
  crypto: { page: "brokers-and-investments", section: "setting-crypto" },
  merchants: { page: "how-balance-learns", section: "setting-merchants" },
  categories: { page: "categories-and-rules", section: "setting-categories" },
  rules: { page: "categories-and-rules", section: "setting-rules" },
  "receipt-inbox": { page: "importing", section: "setting-receipt" },
  categorization: { page: "how-balance-learns", section: "setting-governance" },
  // The two notification topics take their anchors from their own namespaces, which are crossed:
  // the matrix of eight events is `settings.notifMatrix`, the eight services are
  // `settings.notifications`. The register's `labelKey` column says the same thing.
  notifications: { page: "notifications", section: "setting-notif-matrix" },
  "notification-channels": { page: "notifications", section: "setting-notifications" },
  "app-lock": { page: "security", section: "setting-app-lock" },
  "api-keys": { page: "security", section: "setting-api-keys" },
  sessions: { page: "security", section: "setting-sessions" },
  assistant: { page: "copilot", section: "setting-assistant" },
  region: { page: "getting-started", section: "setting-region" },
  system: { page: "backups", section: "setting-system" },
  integrations: { page: "security", section: "setting-integrations" },
  "trusted-proxies": { page: "security", section: "setting-trusted-proxies" },
  logs: { page: "errors", section: "setting-logs" },
};

/**
 * Anchors that used to address a section on the single settings page and no longer match a
 * topic id one-for-one. Sixteen of the twenty do match, so only the moved ones are listed:
 * the three tab wrappers are gone and `apikeys` gained its hyphen.
 */
const LEGACY_ANCHOR_TO_TOPIC: Record<string, SettingsTopicId> = {
  // `useState("eb")` addressed this id; nothing ever answered to it.
  eb: "enable-banking",
  apikeys: "api-keys",
  // `#holdings` opened the wrapper on its first tab, which was Investments. `#system` and
  // `#notifications` already match a topic id, so the other two wrappers need no entry.
  holdings: "assets",
  // A topic of its own until #1820, and a route: its list stands on Assets & liabilities now.
  investments: "assets",
  // MEASURED ON THE REVIEW BUILD, 19 September 2026 (the owner asked whether every reference
  // into the settings still worked): `#accounts` — the "link a bank" button on three empty cards
  // — and `#rules-section` — the way from a transaction to "make a categorisation rule" — both
  // landed on the default topic by fallback, the second with its query dropped and the form
  // shut. The call sites now name their topic; these two entries are the net under any old link.
  accounts: "enable-banking",
  "rules-section": "rules",
};

/** Resolve an old `/settings#<anchor>` fragment to the topic that now owns it. */
export function topicForLegacyAnchor(anchor: string): SettingsTopicId | undefined {
  if (isSettingsTopicId(anchor)) return anchor;
  return LEGACY_ANCHOR_TO_TOPIC[anchor];
}

/**
 * Anchors that addressed something which is now a PLACE on another topic's page rather than a
 * topic, and the element id it carries there.
 *
 * A TOPIC IS ONLY HALF OF WHERE THESE SENT THE READER (#1820). `#investments` opened the
 * investments list; resolved to its topic alone it would open Assets & liabilities at the top, on
 * the assets, and leave the reader to find the list under them. The id travels as the fragment of
 * the new address. Since 1 October 2026 the holdings are rows of that page's one list, which is
 * its first card and carries the id, so the place and the top of the page are the same.
 */
const LEGACY_ANCHOR_TO_PLACE: Record<string, string> = {
  investments: "investments",
  holdings: "investments",
};

/** The element an old anchor addresses on its new topic's page, or undefined for the top. */
export function placeForLegacyAnchor(anchor: string): string | undefined {
  return LEGACY_ANCHOR_TO_PLACE[anchor];
}
