// Mirrors backend/app/schemas/notification.py. Keep both in step.
//   GET /notifications -> Notifications (derived on each request for the active role)
//
// There is no notifications table: the server assembles the inbox from proposals,
// collaborations, the Wall and the opportunity feed. Read / unread is kept in the browser.

export type NotificationKind =
  | "PROPOSAL"
  | "AGREEMENT"
  | "DRAFT_REVIEW"
  | "PAYMENT"
  | "COMMENT"
  | "REACTION"
  | "FOLLOW"
  | "OPPORTUNITY";

export type NotificationCategory = "proposals" | "collaborations" | "wall" | "opportunities";

export type NotificationTargetKind =
  "PROPOSAL" | "COLLABORATION" | "WALL_POST" | "WALL_ME" | "OPPORTUNITY";

export interface NotificationItem {
  /** Changes when there is something new on the object, so read marks reset by themselves. */
  id: string;
  kind: NotificationKind;
  category: NotificationCategory;
  /** The other party's name, when there is one. */
  actor: string | null;
  /** The object: a campaign title or the start of a Wall post. */
  title: string;
  /** A short excerpt, e.g. the comment. */
  body: string | null;
  status: string | null;
  amount: number | null;
  currency: string | null;
  needs_action: boolean;
  target_kind: NotificationTargetKind;
  target_id: string | null;
  created_at: string | null;
}

export interface Notifications {
  role: "BRAND" | "CREATOR" | null;
  items: NotificationItem[];
  /** Items per category. */
  counts: Partial<Record<NotificationCategory, number>>;
}
