import {
  ArrowRight,
  Check,
  Globe,
  Heart,
  MessageCircle,
  Share2,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { useAuthStore } from "@/features/auth/authStore";
import { trans } from "@/i18n";
import type { WallPost } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { initials } from "../campaigns/discovery/format";
import { LinkedCampaignCard } from "./LinkedCampaignCard";
import styles from "./PostCard.module.scss";
import { KIND_ICON } from "./wallFormat";

interface Props {
  post: WallPost;
  busy?: boolean;
  onReact: (post: WallPost, on: boolean) => void;
  onFollow: (post: WallPost, on: boolean) => void;
  onRemove?: (post: WallPost) => void;
  /** In the thread the body is not a link and the comments sit below. */
  inThread?: boolean;
}

// One Wall post: author with role and kind, when and for whom, the text, topics, the linked
// campaign, and the small actions (like, comments, share, apply via the campaign).
export function PostCard({ post: p, busy, onReact, onFollow, onRemove, inThread }: Props) {
  const role = useAuthStore((state) => state.activeRole);
  const [copied, setCopied] = useState(false);
  const Kind = KIND_ICON[p.kind];
  const thread = paths.dashboard.wallPost(p.id);
  const canApply =
    role === "CREATOR" && p.kind === "OPEN_CALL" && p.linked_campaign !== null && !p.is_mine;

  const share = () => {
    void navigator.clipboard
      ?.writeText(`${window.location.origin}${thread}`)
      .then(() => setCopied(true));
  };

  return (
    <article className={mergeClassProp(styles.card, p.kind === "OPEN_CALL" && styles.cardOpenCall)}>
      <header className={styles.head}>
        <span
          className={mergeClassProp(styles.avatar, p.author.role === "BRAND" && styles.avatarBrand)}
          aria-hidden
        >
          {initials(p.author.name)}
        </span>
        <span className={common.textColumn}>
          <span className={styles.authorLine}>
            <strong>{p.author.name}</strong>
            <Badge variant="outline">{trans(`proposals.side.${p.author.role}`)}</Badge>
            <Badge className={mergeClassProp(styles.kind, styles[`kind${p.kind}`])}>
              <Kind data-icon="inline-start" />
              {trans(`wall.kinds.${p.kind}`)}
            </Badge>
          </span>
          <span className={mergeClassProp(common.hint, common.row)}>
            {timeAgo(p.created_at)} ·{" "}
            {p.audience === "FOLLOWERS" ? (
              <Users className={common.iconSmall} aria-hidden />
            ) : (
              <Globe className={common.iconSmall} aria-hidden />
            )}
            {trans(`wall.audience.${p.audience}`)}
          </span>
        </span>
        {!p.is_mine ? (
          <Button
            type="button"
            size="sm"
            variant={p.following_author ? "secondary" : "outline"}
            disabled={busy}
            onClick={() => onFollow(p, !p.following_author)}
          >
            {p.following_author ? (
              <Check data-icon="inline-start" />
            ) : (
              <UserPlus data-icon="inline-start" />
            )}
            {p.following_author ? trans("wall.following") : trans("wall.follow")}
          </Button>
        ) : onRemove ? (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => onRemove(p)}
            aria-label={trans("wall.remove")}
          >
            <Trash2 />
          </Button>
        ) : null}
      </header>

      {inThread ? (
        <p className={styles.body}>{p.body}</p>
      ) : (
        <Link to={thread} className={mergeClassProp(styles.body, styles.bodyLink)}>
          {p.body}
        </Link>
      )}

      {p.topics.length ? (
        <p className={common.rowWrap}>
          {p.topics.map((t) => (
            <Badge key={t} variant="secondary">
              #{t}
            </Badge>
          ))}
        </p>
      ) : null}

      {p.linked_campaign && !inThread ? <LinkedCampaignCard campaign={p.linked_campaign} /> : null}

      <footer className={styles.actions}>
        <span className={common.rowWrap}>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            aria-pressed={p.reacted_by_me}
            className={mergeClassProp(p.reacted_by_me && styles.reacted)}
            onClick={() => onReact(p, !p.reacted_by_me)}
          >
            <Heart data-icon="inline-start" />
            {p.reaction_count}
          </Button>
          <Link to={thread} className={buttonVariants({ variant: "ghost", size: "sm" })}>
            <MessageCircle data-icon="inline-start" />
            {trans("wall.comments", { count: p.reply_count })}
          </Link>
          <Button type="button" size="sm" variant="ghost" onClick={share}>
            {copied ? <Check data-icon="inline-start" /> : <Share2 data-icon="inline-start" />}
            {copied ? trans("wall.copied") : trans("wall.share")}
          </Button>
        </span>
        {canApply && p.linked_campaign ? (
          <Link
            to={paths.dashboard.opportunityApply(p.linked_campaign.id)}
            className={buttonVariants({ size: "sm" })}
          >
            {trans("wall.applyVia")}
            <ArrowRight data-icon="inline-end" />
          </Link>
        ) : p.is_mine && p.kind === "OPEN_CALL" && !inThread ? (
          <Link to={thread} className={buttonVariants({ variant: "outline", size: "sm" })}>
            {trans("wall.seeResponses")}
            <ArrowRight data-icon="inline-end" />
          </Link>
        ) : null}
      </footer>
    </article>
  );
}
