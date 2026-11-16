import {
  BellOff,
  CheckCheck,
  FileSignature,
  Heart,
  type LucideIcon,
  MessageCircle,
  Settings,
  Sparkles,
  UserPlus,
  Wallet,
  FileText,
  Clapperboard,
} from "lucide-react";
import { useCallback, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { notificationService } from "@/services/Notifications/notificationService";
import type {
  NotificationCategory,
  NotificationItem,
  NotificationKind,
} from "@/services/Notifications/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { initials } from "../campaigns/discovery/format";
import styles from "./NotificationsPage.module.scss";

type Tab = "all" | "unread" | NotificationCategory;

const CATEGORIES: NotificationCategory[] = ["proposals", "collaborations", "wall", "opportunities"];

const KIND_ICONS: Record<NotificationKind, LucideIcon> = {
  PROPOSAL: FileText,
  AGREEMENT: FileSignature,
  DRAFT_REVIEW: Clapperboard,
  PAYMENT: Wallet,
  COMMENT: MessageCircle,
  REACTION: Heart,
  FOLLOW: UserPlus,
  OPPORTUNITY: Sparkles,
};

// ---- Read marks: there is no notifications table, so they live in this browser only ----

const READ_KEY = "brandbridge.notifications.read";
const READ_LIMIT = 500;

function loadReadIds(): Set<string> {
  try {
    const raw = localStorage.getItem(READ_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(parsed) ? parsed.filter((v) => typeof v === "string") : []);
  } catch {
    return new Set();
  }
}

function saveReadIds(ids: Set<string>) {
  try {
    localStorage.setItem(READ_KEY, JSON.stringify([...ids].slice(-READ_LIMIT)));
  } catch {
    // Storage blocked or full: the marks last for this visit only.
  }
}

function useReadMarks() {
  const [read, setRead] = useState<Set<string>>(loadReadIds);
  const markRead = useCallback((ids: string[]) => {
    setRead((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => next.add(id));
      saveReadIds(next);
      return next;
    });
  }, []);
  return { read, markRead };
}

// ---- Copy and links built from the item's kind and data ----

function headline(item: NotificationItem, role: "BRAND" | "CREATOR" | null): string {
  const actor = item.actor || trans("notifications.someone");
  if (item.kind === "PROPOSAL") {
    if (item.status === "COUNTER_OFFER")
      return trans("notifications.headline.proposalCountered", { actor });
    if (item.status === "SUBMITTED")
      return role === "CREATOR"
        ? trans("notifications.headline.proposalInvited", { actor })
        : trans("notifications.headline.proposalApplied", { actor });
    return trans("notifications.headline.proposalWaiting", { actor });
  }
  return trans(`notifications.headline.${item.kind}`, { actor });
}

function targetUrl(item: NotificationItem): string {
  const id = item.target_id ?? "";
  switch (item.target_kind) {
    case "PROPOSAL":
      return paths.dashboard.proposalDetail(id);
    case "COLLABORATION":
      return paths.dashboard.collaborationDetail(id);
    case "WALL_POST":
      return paths.dashboard.wallPost(id);
    case "OPPORTUNITY":
      return paths.dashboard.opportunityDetail(id);
    case "WALL_ME":
      return paths.dashboard.wallMe;
  }
}

function dayKey(iso: string | null): string {
  return iso ? new Date(iso).toDateString() : "";
}

/** Consecutive items of the same day, newest day first (the server sorts newest first). */
function groupByDay(items: NotificationItem[]): { key: string; items: NotificationItem[] }[] {
  const out: { key: string; items: NotificationItem[] }[] = [];
  for (const item of items) {
    const key = dayKey(item.created_at);
    const last = out[out.length - 1];
    if (last && last.key === key) last.items.push(item);
    else out.push({ key, items: [item] });
  }
  return out;
}

function dayLabel(key: string): string {
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (key === today.toDateString()) return trans("notifications.today");
  if (key === yesterday.toDateString()) return trans("notifications.yesterday");
  if (!key) return "";
  return new Date(key).toLocaleDateString(undefined, {
    weekday: "long",
    day: "numeric",
    month: "short",
  });
}

// A06 · Notifications: a read-only inbox derived on the server for the active role.
export function NotificationsPage() {
  const role = useAuthStore((state) => state.activeRole);
  // A role switch builds a new inbox, so the list remounts and loads again.
  return <Inbox key={role ?? "none"} />;
}

function Inbox() {
  const [tab, setTab] = useState<Tab>("all");
  const { read, markRead } = useReadMarks();
  const inbox = useApi((signal) => notificationService.list(signal), { immediate: true });

  const items = inbox.data?.items ?? [];
  const unread = items.filter((item) => !read.has(item.id));
  const groups = groupByDay(
    items.filter((item) =>
      tab === "all" ? true : tab === "unread" ? !read.has(item.id) : item.category === tab,
    ),
  );

  if (inbox.error) return <ErrorScreen error={inbox.error} onRetry={() => void inbox.execute()} />;
  if (!inbox.data) return <PageLoader />;
  const data = inbox.data;
  const categories = CATEGORIES.filter(
    (c) => c !== "opportunities" || data.role === "CREATOR" || (data.counts[c] ?? 0) > 0,
  );

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("nav.home"), to: paths.dashboard.home },
              { label: trans("notifications.crumb") },
            ]}
          />
          <h1 className={common.pageTitle}>{trans("notifications.title")}</h1>
          <p className={common.pageDescription}>{trans("notifications.description")}</p>
        </div>
        <div className={common.rowWrap}>
          <Button
            variant="outline"
            disabled={unread.length === 0}
            onClick={() => markRead(unread.map((item) => item.id))}
          >
            <CheckCheck data-icon="inline-start" />
            {trans("notifications.markAllRead")}
          </Button>
          <Link to={paths.dashboard.settings} className={buttonVariants({ variant: "ghost" })}>
            <Settings data-icon="inline-start" />
            {trans("notifications.settingsLink")}
          </Link>
        </div>
      </header>

      <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
        <TabsList className={styles.tabs}>
          <TabsTrigger value="all">
            {trans("notifications.tabs.all")}
            <span className={styles.tabCount}>{items.length}</span>
          </TabsTrigger>
          <TabsTrigger value="unread">
            {trans("notifications.tabs.unread")}
            <span className={styles.tabCount}>{unread.length}</span>
          </TabsTrigger>
          {categories.map((c) => (
            <TabsTrigger key={c} value={c}>
              {trans(`notifications.tabs.${c}`)}
              <span className={styles.tabCount}>{data.counts[c] ?? 0}</span>
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      <Card className={styles.panel}>
        <CardContent className={styles.panelContent}>
          {data.role === null ? (
            <Empty
              title={trans("notifications.empty.title")}
              body={trans("notifications.empty.noProfile")}
            />
          ) : groups.length === 0 ? (
            tab === "unread" ? (
              <Empty
                title={trans("notifications.empty.unreadTitle")}
                body={trans("notifications.empty.unreadBody")}
              />
            ) : (
              <Empty
                title={trans("notifications.empty.title")}
                body={trans("notifications.empty.body")}
              />
            )
          ) : (
            groups.map((group) => (
              <div key={group.key || "undated"} className={styles.group}>
                <h2 className={styles.groupLabel}>{dayLabel(group.key)}</h2>
                <ul className={styles.list}>
                  {group.items.map((item) => (
                    <li key={item.id}>
                      <Row
                        item={item}
                        role={data.role}
                        isUnread={!read.has(item.id)}
                        onOpen={() => markRead([item.id])}
                      />
                    </li>
                  ))}
                </ul>
              </div>
            ))
          )}
        </CardContent>
      </Card>

      <p className={common.hint}>
        {data.role ? `${trans(`notifications.roleNote.${data.role}`)} ` : ""}
        {trans("notifications.readNote")}
      </p>
    </section>
  );
}

// One notification: who, what, the object, when, and the next step. Opening it marks it read.
function Row({
  item,
  role,
  isUnread,
  onOpen,
}: {
  item: NotificationItem;
  role: "BRAND" | "CREATOR" | null;
  isUnread: boolean;
  onOpen: () => void;
}) {
  const Icon = KIND_ICONS[item.kind];
  const isWallPost = item.kind === "COMMENT" || item.kind === "REACTION";
  return (
    <Link
      to={targetUrl(item)}
      onClick={onOpen}
      className={mergeClassProp(styles.row, isUnread && styles.rowUnread)}
    >
      {item.actor ? (
        <Avatar className={styles.avatar}>
          <AvatarFallback>{initials(item.actor)}</AvatarFallback>
        </Avatar>
      ) : (
        <span className={styles.kindIcon}>
          <Icon className={common.icon} aria-hidden />
        </span>
      )}
      <span className={styles.text}>
        <span className={styles.headline}>
          {headline(item, role)}
          {item.amount != null ? (
            <span className={styles.amount}>
              {" · "}
              {formatCurrency(item.amount, item.currency ?? "INR")}
            </span>
          ) : null}
        </span>
        {item.title ? (
          <span className={common.hint}>
            {isWallPost ? trans("notifications.onPost", { post: item.title }) : item.title}
          </span>
        ) : null}
        {item.body ? <span className={styles.excerpt}>{item.body}</span> : null}
        <span className={styles.actionLine}>
          <span
            className={buttonVariants({
              variant: item.needs_action ? "outline" : "ghost",
              size: "xs",
            })}
          >
            {trans(`notifications.action.${item.kind}`)}
          </span>
          {item.needs_action ? (
            <span className={styles.waiting}>{trans("notifications.waitingOnYou")}</span>
          ) : null}
        </span>
      </span>
      <span className={styles.meta}>
        <span className={common.hint}>{timeAgo(item.created_at)}</span>
        {isUnread ? (
          <span className={styles.unreadDot}>
            <span className={common.srOnly}>{trans("notifications.unread")}</span>
          </span>
        ) : null}
      </span>
    </Link>
  );
}

// "You are up to date" and the other empty states.
function Empty({ title, body }: { title: string; body: string }) {
  return (
    <div className={styles.empty}>
      <BellOff className={common.iconLarge} aria-hidden />
      <p className={styles.emptyTitle}>{title}</p>
      <p className={common.mutedText}>{body}</p>
    </div>
  );
}

export { NotificationsPage as Component };
