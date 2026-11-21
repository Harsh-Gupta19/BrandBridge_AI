import { BellOff, CheckCheck, Settings } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuthStore } from "@/features/auth/authStore";
import { NotificationRow } from "@/features/notifications/NotificationRow";
import { useReadMarks } from "@/features/notifications/readMarks";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { notificationService } from "@/services/Notifications/notificationService";
import type { NotificationCategory, NotificationItem } from "@/services/Notifications/types";
import common from "@/common.module.scss";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import styles from "./NotificationsPage.module.scss";

type Tab = "all" | "unread" | NotificationCategory;

const CATEGORIES: NotificationCategory[] = ["proposals", "collaborations", "wall", "opportunities"];

const isToday = (iso: string | null) =>
  Boolean(iso) && new Date(iso as string).toDateString() === new Date().toDateString();

// A06 · Notifications, the full list ("View all" from the bell): a read-only inbox derived on
// the server for the active role.
export function NotificationsPage() {
  const role = useAuthStore((state) => state.activeRole);
  // A role switch builds a new inbox, so the list remounts and loads again.
  return <Inbox key={role ?? "none"} />;
}

function Inbox() {
  const [tab, setTab] = useState<Tab>("all");
  const read = useReadMarks((state) => state.read);
  const markRead = useReadMarks((state) => state.markRead);
  const inbox = useApi((signal) => notificationService.list(signal), { immediate: true });

  if (inbox.error) return <ErrorScreen error={inbox.error} onRetry={() => void inbox.execute()} />;
  if (!inbox.data) return <PageLoader />;
  const data = inbox.data;
  const items = data.items;
  const isUnread = (item: NotificationItem) => !read.has(item.id);
  const unread = items.filter(isUnread);
  // Unread first, then the server's order (newest first); grouped Today / Earlier.
  const shown = items
    .filter((item) =>
      tab === "all" ? true : tab === "unread" ? isUnread(item) : item.category === tab,
    )
    .map((item, index) => ({ item, index }))
    .sort((a, b) => Number(isUnread(b.item)) - Number(isUnread(a.item)) || a.index - b.index)
    .map(({ item }) => item);
  const groups = [
    { label: trans("notifications.today"), items: shown.filter((i) => isToday(i.created_at)) },
    { label: trans("notifications.earlier"), items: shown.filter((i) => !isToday(i.created_at)) },
  ].filter((group) => group.items.length > 0);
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
          <Link
            to={paths.dashboard.notificationSettings}
            className={buttonVariants({ variant: "ghost" })}
          >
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
            tab === "unread" && items.length ? (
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
              <div key={group.label} className={styles.group}>
                <h2 className={styles.groupLabel}>{group.label}</h2>
                <ul className={styles.list}>
                  {group.items.map((item) => (
                    <li key={item.id}>
                      <NotificationRow
                        item={item}
                        role={data.role}
                        isUnread={isUnread(item)}
                        onClick={() => markRead([item.id])}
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
