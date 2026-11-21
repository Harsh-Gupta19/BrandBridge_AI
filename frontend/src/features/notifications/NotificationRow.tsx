import {
  Clapperboard,
  FileSignature,
  FileText,
  Heart,
  type LucideIcon,
  MessageCircle,
  Sparkles,
  UserPlus,
  Wallet,
} from "lucide-react";
import { type ComponentPropsWithoutRef, forwardRef } from "react";
import { Link } from "react-router-dom";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { buttonVariants } from "@/components/ui/button";
import { trans } from "@/i18n";
import type { NotificationItem, NotificationKind } from "@/services/Notifications/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import {
  nameInitials,
  notificationHeadline,
  type NotificationRole,
  notificationTarget,
} from "./notificationCopy";
import styles from "./NotificationRow.module.scss";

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

interface NotificationRowProps extends Omit<ComponentPropsWithoutRef<"a">, "href" | "role"> {
  item: NotificationItem;
  role: NotificationRole;
  isUnread: boolean;
  /** The bell's list: the next-step button shows only when something waits on the user. */
  compact?: boolean;
}

// One notification: who, what, the object, when, and the next step. The whole row is the link.
// Used by the bell's list in the header and by the Notifications page.
export const NotificationRow = forwardRef<HTMLAnchorElement, NotificationRowProps>(
  function NotificationRow({ item, role, isUnread, compact, className, ...rest }, ref) {
    const Icon = KIND_ICONS[item.kind];
    const isWallPost = item.kind === "COMMENT" || item.kind === "REACTION";
    const to = notificationTarget(item);
    const body = (
      <>
        {item.actor ? (
          <Avatar className={styles.avatar}>
            <AvatarFallback>{nameInitials(item.actor)}</AvatarFallback>
          </Avatar>
        ) : (
          <span className={styles.kindIcon}>
            <Icon className={common.icon} aria-hidden />
          </span>
        )}
        <span className={styles.text}>
          <span className={styles.headline}>
            {notificationHeadline(item, role)}
            {item.amount != null ? (
              <span className={styles.amount}>
                {" — "}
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
          {!to ? (
            <span className={common.hint}>{trans("notifications.gone")}</span>
          ) : item.needs_action || !compact ? (
            <span className={styles.actionLine}>
              <span
                className={buttonVariants({
                  variant: item.needs_action ? "outline" : "ghost",
                  size: "xs",
                })}
              >
                {trans(`notifications.action.${item.kind}`)}
              </span>
              {item.needs_action && !compact ? (
                <span className={styles.waiting}>{trans("notifications.waitingOnYou")}</span>
              ) : null}
            </span>
          ) : null}
        </span>
        <span className={styles.meta}>
          <span className={common.hint}>{timeAgo(item.created_at)}</span>
          {isUnread ? (
            <span className={styles.unreadDot}>
              <span className={common.srOnly}>{trans("notifications.unread")}</span>
            </span>
          ) : null}
        </span>
      </>
    );
    const rowClass = mergeClassProp(styles.row, isUnread && styles.rowUnread, className);
    if (!to) {
      // The object is gone: greyed, and it opens nothing.
      return <span className={mergeClassProp(rowClass, styles.rowGone)}>{body}</span>;
    }
    return (
      <Link ref={ref} to={to} className={rowClass} {...rest}>
        {body}
      </Link>
    );
  },
);
