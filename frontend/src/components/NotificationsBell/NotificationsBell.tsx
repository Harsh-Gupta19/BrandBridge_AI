import { Bell, CheckCheck, FileText, Settings } from "lucide-react";
import { Popover } from "radix-ui";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuthStore } from "@/features/auth/authStore";
import { InitialsAvatar } from "@/features/matching/MatchParts";
import { percent, rupees, toneOf } from "@/features/matching/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { notificationService } from "@/services/Notifications/notificationService";
import type { NotificationItem } from "@/services/Notifications/types";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./NotificationsBell.module.scss";

const SHOWN = 6;
const REFRESH_MS = 60_000;
const DAY_MS = 86_400_000;

// Read marks live in this browser (there is no notifications table): one set per user and role.
const readKey = (userId: string, role: string) => `brandbridge.notifications.read.${userId}.${role}`;

function readMarks(key: string): Set<string> {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(key) ?? "[]");
    return new Set(Array.isArray(stored) ? stored.filter((v): v is string => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

/** Where a row leads: the object, opened for the person who must act (A06 → C04 / C07 / …). */
function targetOf(item: NotificationItem): string | null {
  const id = item.target_id;
  switch (item.target_kind) {
    case "PROPOSAL":
      return id ? paths.dashboard.proposalDetail(id) : null;
    case "COLLABORATION":
      return id ? paths.dashboard.collaborationDetail(id) : null;
    case "WALL_POST":
      return id ? paths.dashboard.wallPost(id) : null;
    case "WALL_ME":
      return paths.dashboard.wallMe;
    case "OPPORTUNITY":
      return paths.dashboard.opportunities;
    case "DOCUMENT":
      return paths.dashboard.knowledge;
    default:
      return null;
  }
}

/** The bold first line, e.g. "Meera Iyer applied — ₹9,000". */
function headline(item: NotificationItem, role: string | null): string {
  const actor = item.actor ?? "—";
  const amount = rupees(item.amount);
  switch (item.kind) {
    case "PROPOSAL":
      if (item.amount == null) return trans("notifications.lines.PROPOSAL_NO_AMOUNT", { actor });
      if (item.status === "COUNTER_OFFER") return trans("notifications.lines.PROPOSAL_COUNTER", { actor, amount });
      return trans(role === "CREATOR" ? "notifications.lines.PROPOSAL_NEW_BRAND" : "notifications.lines.PROPOSAL_NEW", { actor, amount });
    case "DOCUMENT":
      return trans(item.status === "FAILED" ? "notifications.lines.DOCUMENT_FAILED" : "notifications.lines.DOCUMENT_READY", { title: item.title });
    case "OPPORTUNITY":
      return trans("notifications.lines.OPPORTUNITY", { title: item.title });
    default:
      return trans(`notifications.lines.${item.kind}`, { actor });
  }
}

/** The muted second line: the object and what to do next. */
function detail(item: NotificationItem): string {
  const parts: string[] = [];
  switch (item.kind) {
    case "PROPOSAL":
      parts.push(item.title);
      if (item.previous_amount != null && item.previous_amount !== item.amount)
        parts.push(trans("notifications.details.offered", { amount: rupees(item.previous_amount) }));
      if (item.match != null) parts.push(trans("notifications.match", { value: percent(item.match) }));
      return parts.join(" · ");
    case "AGREEMENT":
      return trans("notifications.details.agreement", { title: item.title, actor: item.actor ?? "—" });
    case "DRAFT_REVIEW":
      return trans("notifications.details.review", { title: item.title });
    case "PAYMENT":
      return trans("notifications.details.payment", { title: item.title });
    case "DOCUMENT":
      if (item.status === "FAILED") return trans("notifications.details.documentFailed");
      return item.pages
        ? trans("notifications.details.documentReady", { pages: item.pages })
        : trans("notifications.details.documentReadyNoPages");
    case "OPPORTUNITY":
      return item.amount != null
        ? trans("notifications.details.opportunity", { brand: item.actor ?? "—", amount: rupees(item.amount) })
        : trans("notifications.details.opportunityNoAmount", { brand: item.actor ?? "—" });
    default:
      return item.body ?? item.title;
  }
}

/** The small action button the mock shows on rows that need the reader. */
function actionLabel(item: NotificationItem): string | null {
  if (!item.needs_action) return null;
  switch (item.kind) {
    case "PROPOSAL":
      return trans("notifications.actions.review");
    case "DRAFT_REVIEW":
      return trans("notifications.actions.openDraft");
    case "AGREEMENT":
      return trans("notifications.actions.approve");
    case "PAYMENT":
      return trans("notifications.actions.pay");
    default:
      return trans("notifications.actions.open");
  }
}

/** "5h ago" within six hours, "09:30" earlier today, "10 Oct, 21:12" before. */
function when(value: string | null, now: number): string {
  if (!value) return "";
  const at = new Date(value);
  const ms = now - at.getTime();
  if (Number.isNaN(ms)) return "";
  if (ms < 3_600_000) return trans("notifications.minutesAgo", { count: Math.max(1, Math.round(ms / 60_000)) });
  if (ms < 6 * 3_600_000) return trans("notifications.hoursAgo", { count: Math.round(ms / 3_600_000) });
  const time = at.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (new Date(now).toDateString() === at.toDateString()) return time;
  const day = at.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  return ms < 7 * DAY_MS ? `${day}, ${time}` : day;
}

/** A06 Notifications (v10): the bell in the header opens what changed since the last visit, with
 * the next action one click away. Grouped Today / Earlier, unread first. */
export function NotificationsBell() {
  const user = useAuthStore((state) => state.user);
  const role = useAuthStore((state) => state.activeRole);
  const inbox = useApi(notificationService.list);
  const { execute } = inbox;
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"all" | "unread">("all");
  const [all, setAll] = useState(false);
  const key = user && role ? readKey(user.id, role) : null;
  const [read, setRead] = useState<Set<string>>(() => (key ? readMarks(key) : new Set()));

  useEffect(() => setRead(key ? readMarks(key) : new Set()), [key]);

  // Load on sign-in / role change, then every minute and whenever the bell opens.
  useEffect(() => {
    if (!role) return;
    void execute();
    const timer = window.setInterval(() => void execute(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [execute, role]);
  useEffect(() => {
    if (open) void execute();
  }, [execute, open]);

  const save = useCallback(
    (next: Set<string>) => {
      setRead(next);
      if (!key) return;
      try {
        window.localStorage.setItem(key, JSON.stringify([...next]));
      } catch {
        // Private mode or a full store: read marks still work until the page reloads.
      }
    },
    [key],
  );

  const items = useMemo(() => inbox.data?.items ?? [], [inbox.data]);
  const unread = items.filter((item) => !read.has(item.id));
  const now = Date.now();
  const listed = (tab === "unread" ? unread : items)
    .slice()
    // Unread first, then newest (the API already sends newest first).
    .sort((a, b) => Number(read.has(a.id)) - Number(read.has(b.id)));
  const shown = all ? listed : listed.slice(0, SHOWN);
  const startOfToday = new Date(new Date(now).toDateString()).getTime();
  const isToday = (item: NotificationItem) => item.created_at != null && new Date(item.created_at).getTime() >= startOfToday;
  const groups = [
    { label: trans("notifications.today"), rows: shown.filter(isToday) },
    { label: trans("notifications.earlier"), rows: shown.filter((item) => !isToday(item)) },
  ].filter((group) => group.rows.length > 0);

  const markRead = (item: NotificationItem) => {
    if (read.has(item.id)) return;
    save(new Set([...read, item.id]));
  };
  const markAll = () => save(new Set([...read, ...items.map((item) => item.id)]));
  const close = () => setOpen(false);

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button
          type="button"
          className={styles.bell}
          aria-label={unread.length ? trans("notifications.bellUnread", { count: unread.length }) : trans("notifications.bell")}
        >
          <Bell aria-hidden className={styles.bellIcon} />
          {unread.length > 0 && <span className={styles.dot} aria-hidden />}
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={8} className={styles.panel} aria-label={trans("notifications.title")}>
          <div className={styles.head}>
            <h2 className={styles.title}>{trans("notifications.title")}</h2>
            <button type="button" className={styles.markAll} onClick={markAll} disabled={unread.length === 0}>
              <CheckCheck aria-hidden className={styles.markAllIcon} />
              {trans("notifications.markAll")}
            </button>
          </div>
          <div className={styles.tabs} role="tablist">
            <button type="button" role="tab" aria-selected={tab === "all"} className={mergeClassProp(styles.tab, tab === "all" && styles.tabOn)} onClick={() => setTab("all")}>
              {trans("notifications.all")}
            </button>
            <button type="button" role="tab" aria-selected={tab === "unread"} className={mergeClassProp(styles.tab, tab === "unread" && styles.tabOn)} onClick={() => setTab("unread")}>
              {trans("notifications.unread")} <span className={styles.tabCount}>{unread.length}</span>
            </button>
          </div>

          <div className={styles.body}>
            {!inbox.data && !inbox.error && (
              <div className={styles.skeletons}>
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className={styles.skeletonRow} />
                ))}
              </div>
            )}
            {inbox.error && !inbox.data && <p className={styles.empty}>{inbox.error.message}</p>}
            {inbox.data && listed.length === 0 && (
              <p className={styles.empty}>{trans(tab === "unread" ? "notifications.emptyUnread" : "notifications.empty")}</p>
            )}
            {groups.map((group) => (
              <section key={group.label} aria-label={group.label}>
                <p className={styles.group}>{group.label}</p>
                <ul className={styles.list}>
                  {group.rows.map((item) => {
                    const to = targetOf(item);
                    const isUnread = !read.has(item.id);
                    const action = actionLabel(item);
                    const body = (
                      <>
                        {item.kind === "DOCUMENT" ? (
                          <span className={styles.docIcon} aria-hidden>
                            <FileText />
                          </span>
                        ) : (
                          <InitialsAvatar name={item.actor ?? item.title} tone={toneOf(item.actor ?? item.id)} />
                        )}
                        <span className={styles.text}>
                          <span className={styles.line}>{headline(item, role)}</span>
                          <span className={styles.detail}>{detail(item)}</span>
                          {action && to && <span className={styles.action}>{action}</span>}
                          {!to && <span className={styles.detail}>{trans("notifications.gone")}</span>}
                        </span>
                        <span className={styles.meta}>
                          <span className={styles.time}>{when(item.created_at, now)}</span>
                          {isUnread && <span className={styles.unreadDot} aria-label={trans("notifications.unread")} />}
                        </span>
                      </>
                    );
                    return (
                      <li key={item.id} className={mergeClassProp(styles.item, isUnread && styles.itemUnread, !to && styles.itemGone)}>
                        {to ? (
                          <Link
                            to={to}
                            className={styles.itemLink}
                            onClick={() => {
                              markRead(item);
                              close();
                            }}
                          >
                            {body}
                          </Link>
                        ) : (
                          <div className={styles.itemLink}>{body}</div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </div>

          <div className={styles.foot}>
            <Button variant="ghost" size="sm" disabled title={trans("matching.opps.laterHint")}>
              <Settings aria-hidden />
              {trans("notifications.settings")}
            </Button>
            {!all && listed.length > SHOWN && (
              <button type="button" className={styles.viewAll} onClick={() => setAll(true)}>
                {trans("notifications.viewAll")}
              </button>
            )}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
