import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  CalendarX2,
  CircleUserRound,
  CornerDownLeft,
  FileText,
  Handshake,
  History,
  House,
  IndianRupee,
  type LucideIcon,
  Megaphone,
  MessagesSquare,
  Plus,
  Search,
  Sparkles,
  Users,
} from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useMemo, useState } from "react";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Kbd } from "@/components/ui/kbd";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuthStore } from "@/features/auth/authStore";
import { Highlight } from "@/features/search/Highlight";
import {
  hitLink,
  kindIcon,
  kindOrder,
  queryWords,
  readRecent,
  rememberSearch,
} from "@/features/search/searchHits";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans, type TranslationKey } from "@/i18n";
import type { UserRole } from "@/services/Auth/types";
import { searchService } from "@/services/Search/searchService";
import { mergeClassProp } from "@/utils/mergeClassProp";
import common from "@/common.module.scss";

import styles from "./CommandPalette.module.scss";

const MIN_QUERY = 2;
const DEBOUNCE_MS = 200;

// One row the keyboard can land on: a search hit, a recent search, a page or an action.
interface Entry {
  id: string;
  group: string;
  isHit: boolean;
  Icon: LucideIcon;
  title: ReactNode;
  hint?: ReactNode;
  right?: ReactNode;
  run: () => void;
}

interface Shortcut {
  key: string;
  labelKey: TranslationKey;
  hintKey: TranslationKey;
  Icon: LucideIcon;
  to: string;
}

const jump = (key: string, Icon: LucideIcon, to: string): Shortcut => ({
  key,
  labelKey: `palette.jump.${key}.label` as TranslationKey,
  hintKey: `palette.jump.${key}.hint` as TranslationKey,
  Icon,
  to,
});

const act = (key: string, Icon: LucideIcon, to: string): Shortcut => ({
  key,
  labelKey: `palette.action.${key}.label` as TranslationKey,
  hintKey: `palette.action.${key}.hint` as TranslationKey,
  Icon,
  to,
});

// Pages each role can jump to, and the actions it can start.
function shortcutsFor(role: UserRole | null): { pages: Shortcut[]; actions: Shortcut[] } {
  if (role === "CREATOR") {
    return {
      pages: [
        jump("home", House, paths.dashboard.home),
        jump("opportunities", Sparkles, paths.dashboard.opportunities),
        jump("proposals", FileText, paths.dashboard.proposals),
        jump("collaborations", Handshake, paths.dashboard.collaborations),
        jump("wall", MessagesSquare, paths.dashboard.wall),
        jump("myProfile", CircleUserRound, paths.dashboard.myProfile),
      ],
      actions: [
        act("editRates", IndianRupee, paths.dashboard.creatorSetup.ratesAvailability),
        act("blockDates", CalendarX2, paths.dashboard.myAvailability),
      ],
    };
  }
  return {
    pages: [
      jump("home", House, paths.dashboard.home),
      jump("campaigns", Megaphone, paths.dashboard.campaigns),
      jump("creators", Users, paths.dashboard.creators),
      jump("recommendations", Sparkles, paths.dashboard.recommendations),
      jump("proposals", FileText, paths.dashboard.proposals),
      jump("collaborations", Handshake, paths.dashboard.collaborations),
      jump("wall", MessagesSquare, paths.dashboard.wall),
    ],
    actions: [act("newCampaign", Plus, paths.dashboard.newCampaign.root)],
  };
}

// A04 · The header search box; opens the quick-search palette (click, Ctrl+K or ⌘K).
export function CommandPalette({ className }: { className?: string }) {
  const role = useAuthStore((s) => s.activeRole);
  const { navigateTo } = useAppNavigate();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const results = useApi((signal, q: string) => searchService.search(signal, q));
  const { execute, reset } = results;
  const term = query.trim();
  const searching = term.length >= MIN_QUERY;

  // Ctrl+K / ⌘K opens the palette from any dashboard page.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Search a moment after typing stops; useApi cancels the previous request.
  useEffect(() => {
    if (!open || !searching) {
      reset();
      return;
    }
    const timer = window.setTimeout(() => void execute(term), DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [execute, open, reset, searching, term]);

  const entries = useMemo<Entry[]>(() => {
    const close = () => {
      setOpen(false);
      setQuery("");
    };
    const go = (to: string, remember: boolean) => {
      if (remember) rememberSearch(term);
      close();
      navigateTo(to);
    };
    const { pages, actions } = shortcutsFor(role);
    const words = queryWords(term);
    const shortcut = (s: Shortcut, group: string): Entry => ({
      id: `${group}-${s.key}`,
      group,
      isHit: false,
      Icon: s.Icon,
      title: <Highlight text={trans(s.labelKey)} words={words} />,
      hint: trans(s.hintKey),
      run: () => go(s.to, false),
    });

    if (!searching) {
      return [
        ...readRecent().map((r) => ({
          id: `recent-${r}`,
          group: trans("palette.recent"),
          isHit: false,
          Icon: History,
          title: r,
          run: () => setQuery(r),
        })),
        ...pages.map((s) => shortcut(s, trans("palette.jumpTo"))),
        ...actions.map((s) => shortcut(s, trans("palette.actions"))),
      ];
    }

    const hits: Entry[] = [];
    const data = results.data?.query === term ? results.data : undefined;
    for (const kind of kindOrder(role)) {
      for (const hit of data?.groups[kind] ?? []) {
        const to = hitLink(hit, role);
        if (!to) continue; // no page this role can open yet
        hits.push({
          id: `${kind}-${hit.id}`,
          group: trans(`palette.groups.${kind}`),
          isHit: true,
          Icon: kindIcon[kind],
          title: <Highlight text={hit.title} words={words} />,
          hint: hit.subtitle ? <Highlight text={hit.subtitle} words={words} /> : undefined,
          right:
            hit.reason === "name" ? (
              <Badge variant="secondary">{trans("palette.nameMatch")}</Badge>
            ) : (
              <span
                className={styles.similarity}
                title={trans("palette.similarTitle", { value: (hit.similarity ?? 0).toFixed(2) })}
              >
                {Math.round((hit.similarity ?? 0) * 100)}%
              </span>
            ),
          run: () => go(to, true),
        });
      }
    }
    const lower = term.toLowerCase();
    const matching = (s: Shortcut) => trans(s.labelKey).toLowerCase().includes(lower);
    return [
      ...hits,
      ...pages.filter(matching).map((s) => shortcut(s, trans("palette.jumpTo"))),
      ...actions.filter(matching).map((s) => shortcut(s, trans("palette.actions"))),
    ];
  }, [navigateTo, results.data, role, searching, term]);

  useEffect(() => setActive(0), [entries]);

  useEffect(() => {
    document.getElementById(`palette-option-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const close = () => {
    setOpen(false);
    setQuery("");
  };

  const seeAll = () => {
    rememberSearch(term);
    close();
    navigateTo(paths.dashboard.searchFor(term));
  };

  const hitCount = entries.filter((e) => e.isHit).length;
  const loading =
    searching && !results.error && (results.isLoading || results.data?.query !== term);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!entries.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((i) => (i + step + entries.length) % entries.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const entry = entries[active];
      if (entry) entry.run();
      else if (searching) seeAll();
    }
  };

  return (
    <>
      <button
        type="button"
        className={mergeClassProp(styles.trigger, className)}
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
      >
        <Search className={styles.triggerIcon} aria-hidden />
        <span className={styles.triggerText}>{trans("palette.trigger")}</span>
        <Kbd className={styles.triggerKbd}>{trans("palette.shortcut")}</Kbd>
      </button>

      <Dialog open={open} onOpenChange={(next) => (next ? setOpen(true) : close())}>
        <DialogContent className={styles.dialog} showCloseButton={false}>
          <DialogTitle className={common.srOnly}>{trans("palette.title")}</DialogTitle>
          <DialogDescription className={common.srOnly}>
            {trans("palette.tooShort")}
          </DialogDescription>

          <div className={styles.inputRow}>
            <Search className={styles.inputIcon} aria-hidden />
            <input
              className={styles.input}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder={trans("palette.placeholder")}
              aria-label={trans("palette.title")}
              role="combobox"
              aria-expanded
              aria-controls="palette-list"
              aria-activedescendant={entries.length ? `palette-option-${active}` : undefined}
              maxLength={200}
              autoFocus
            />
            <Kbd>{trans("palette.escKey")}</Kbd>
          </div>

          {searching ? (
            <div className={styles.status}>
              <span>
                {trans("palette.resultsFor", { count: loading ? "…" : hitCount })}{" "}
                <strong className={styles.statusQuery}>{term}</strong>
              </span>
              {role ? (
                <span>
                  {trans("palette.searchingAs", { role: trans(`palette.roles.${role}`) })}
                </span>
              ) : null}
            </div>
          ) : null}

          <div className={styles.body}>
            {loading && hitCount === 0 ? (
              <div className={styles.skeletons}>
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className={styles.skeletonRow} />
                ))}
              </div>
            ) : null}

            {!loading && searching && hitCount === 0 ? (
              <p className={styles.empty}>
                {results.error ? results.error.message : trans("palette.noResults", { q: term })}
              </p>
            ) : null}

            <ul id="palette-list" role="listbox" className={styles.list}>
              {entries.map((entry, i) => {
                const startsGroup = i === 0 || entries[i - 1]?.group !== entry.group;
                return (
                  <li key={entry.id} role="presentation">
                    {startsGroup ? <p className={styles.groupLabel}>{entry.group}</p> : null}
                    <div
                      id={`palette-option-${i}`}
                      role="option"
                      tabIndex={-1}
                      aria-selected={i === active}
                      className={mergeClassProp(styles.item, i === active && styles.itemActive)}
                      onMouseMove={() => setActive(i)}
                      onClick={entry.run}
                    >
                      <span className={styles.itemIcon}>
                        <entry.Icon aria-hidden />
                      </span>
                      <span className={styles.itemText}>
                        <span className={styles.itemTitle}>{entry.title}</span>
                        {entry.hint ? <span className={styles.itemHint}>{entry.hint}</span> : null}
                      </span>
                      {entry.right}
                      {i === active ? (
                        <Kbd>
                          <CornerDownLeft aria-hidden />
                        </Kbd>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>

          <div className={styles.footer}>
            <span className={styles.keys}>
              <Kbd>
                <ArrowUp aria-hidden />
              </Kbd>
              <Kbd>
                <ArrowDown aria-hidden />
              </Kbd>
              {trans("palette.navigate")}
              <Kbd>
                <CornerDownLeft aria-hidden />
              </Kbd>
              {trans("palette.open")}
              <Kbd>{trans("palette.escKey")}</Kbd>
              {trans("palette.close")}
            </span>
            {searching ? (
              <button type="button" className={styles.seeAll} onClick={seeAll}>
                {trans("palette.seeAll", { q: term })}
                <ArrowRight className={common.iconSmall} aria-hidden />
              </button>
            ) : (
              <span className={styles.keys}>{trans("palette.tooShort")}</span>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
