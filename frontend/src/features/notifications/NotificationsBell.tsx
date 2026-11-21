import { Bell, BellOff, CheckCheck, Settings } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { trans } from "@/i18n";
import type { NotificationItem, Notifications } from "@/services/Notifications/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { notificationTarget } from "./notificationCopy";
import { NotificationRow } from "./NotificationRow";
import { useReadMarks } from "./readMarks";
import styles from "./NotificationsBell.module.scss";

type Tab = "all" | "unread";

/** How many rows the bell lists; "View all" opens the rest. */
const SHOWN = 6;

const isToday = (iso: string | null) =>
  Boolean(iso) && new Date(iso as string).toDateString() === new Date().toDateString();

interface NotificationsBellProps {
  /** The active role's inbox; undefined while it loads. */
  inbox: Notifications | undefined;
  /** Called when the list opens, so the header can read the inbox again. */
  onOpen: () => void;
}

// A06 · The bell in the header: a dot while something is unread, and a list of what changed
// (Today / Earlier, unread first) with the next step one click away. "View all" opens the page.
export function NotificationsBell({ inbox, onOpen }: NotificationsBellProps) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("all");
  const read = useReadMarks((state) => state.read);
  const markRead = useReadMarks((state) => state.markRead);

  const items = inbox?.items ?? [];
  const unread = items.filter((item) => !read.has(item.id));
  const isUnread = (item: NotificationItem) => !read.has(item.id);
  // Unread first, then the server's order (newest first).
  const ordered = (tab === "unread" ? unread : items)
    .map((item, index) => ({ item, index }))
    .sort((a, b) => Number(isUnread(b.item)) - Number(isUnread(a.item)) || a.index - b.index)
    .slice(0, SHOWN)
    .map(({ item }) => item);
  const groups = [
    { label: trans("notifications.today"), items: ordered.filter((i) => isToday(i.created_at)) },
    { label: trans("notifications.earlier"), items: ordered.filter((i) => !isToday(i.created_at)) },
  ].filter((group) => group.items.length > 0);

  return (
    <DropdownMenu
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) onOpen();
      }}
    >
      <DropdownMenuTrigger
        className={mergeClassProp(
          buttonVariants({ variant: "ghost", size: "icon" }),
          styles.trigger,
        )}
        aria-label={
          unread.length
            ? trans("notifications.bellUnread", { count: unread.length })
            : trans("notifications.bell")
        }
      >
        <Bell aria-hidden />
        {unread.length ? <span className={styles.dot} aria-hidden /> : null}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={8} className={styles.panel}>
        <div className={styles.head}>
          <span className={styles.title}>{trans("notifications.title")}</span>
          <DropdownMenuItem
            className={styles.markAll}
            disabled={unread.length === 0}
            // Stays open: the rows lose their tint in place.
            onSelect={(event) => {
              event.preventDefault();
              markRead(unread.map((item) => item.id));
            }}
          >
            <CheckCheck aria-hidden />
            {trans("notifications.markAllRead")}
          </DropdownMenuItem>
        </div>

        <div className={styles.tabs}>
          {(["all", "unread"] as const).map((value) => (
            <DropdownMenuItem
              key={value}
              className={mergeClassProp(styles.tab, tab === value && styles.tabCurrent)}
              aria-current={tab === value ? "true" : undefined}
              onSelect={(event) => {
                event.preventDefault();
                setTab(value);
              }}
            >
              {trans(`notifications.tabs.${value}`)}
              {value === "unread" && unread.length ? (
                <span className={styles.tabCount}>{unread.length}</span>
              ) : null}
            </DropdownMenuItem>
          ))}
        </div>

        <div className={styles.list}>
          {!inbox ? (
            <div className={styles.loading}>
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} className={styles.skeletonRow} />
              ))}
            </div>
          ) : groups.length === 0 ? (
            <div className={styles.empty}>
              <BellOff className={common.iconLarge} aria-hidden />
              <p className={styles.emptyTitle}>
                {tab === "unread" && items.length
                  ? trans("notifications.empty.unreadTitle")
                  : trans("notifications.empty.title")}
              </p>
              <p className={common.hint}>
                {inbox.role === null
                  ? trans("notifications.empty.noProfile")
                  : tab === "unread" && items.length
                    ? trans("notifications.empty.unreadBody")
                    : trans("notifications.empty.body")}
              </p>
            </div>
          ) : (
            groups.map((group) => (
              <div key={group.label}>
                <p className={styles.groupLabel}>{group.label}</p>
                {group.items.map((item) =>
                  notificationTarget(item) ? (
                    <DropdownMenuItem key={item.id} asChild>
                      <NotificationRow
                        item={item}
                        role={inbox.role}
                        isUnread={isUnread(item)}
                        compact
                        onClick={() => markRead([item.id])}
                      />
                    </DropdownMenuItem>
                  ) : (
                    // Its object is gone: not a menu item, it opens nothing.
                    <NotificationRow
                      key={item.id}
                      item={item}
                      role={inbox.role}
                      isUnread={isUnread(item)}
                      compact
                    />
                  ),
                )}
              </div>
            ))
          )}
        </div>

        <div className={styles.foot}>
          <DropdownMenuItem asChild>
            <Link to={paths.dashboard.notificationSettings} className={styles.footLink}>
              <Settings aria-hidden />
              {trans("notifications.settingsLink")}
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild>
            <Link
              to={paths.dashboard.notifications}
              className={mergeClassProp(styles.footLink, styles.viewAll)}
            >
              {trans("notifications.viewAll")}
            </Link>
          </DropdownMenuItem>
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
