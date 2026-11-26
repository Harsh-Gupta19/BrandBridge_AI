import {
  ArrowRight,
  Check,
  CircleSlash,
  Globe,
  Heart,
  Link2,
  MessageCircle,
  MoreHorizontal,
  Share2,
  Trash2,
  UserMinus,
  UserPlus,
  Users,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAuthStore } from "@/features/auth/authStore";
import { trans } from "@/i18n";
import type { WallPost } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";
import { plural } from "@/utils/plural";

import { initials } from "../campaigns/discovery/format";
import { LinkedCampaignCard } from "./LinkedCampaignCard";
import styles from "./PostCard.module.scss";
import { isClosed, KIND_ICON } from "./wallFormat";

interface Props {
  post: WallPost;
  busy?: boolean;
  onReact: (post: WallPost, on: boolean) => void;
  onFollow: (post: WallPost, on: boolean) => void;
  onRemove?: (post: WallPost) => void;
  /** In the thread the body is not a link, the campaign has its own card below. */
  inThread?: boolean;
  /** My proposal on the linked campaign, when the page knows it better than the post does. */
  myProposalId?: string | null;
}

// One Wall post: author with role and kind, when and for whom, the text, topics, the linked
// campaign, the small actions (like, comments, share, apply via the campaign) and its menu.
export function PostCard({
  post: p,
  busy,
  onReact,
  onFollow,
  onRemove,
  inThread,
  myProposalId,
}: Props) {
  const role = useAuthStore((state) => state.activeRole);
  const [copied, setCopied] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const Kind = KIND_ICON[p.kind];
  const thread = paths.dashboard.wallPost(p.id);
  const closed = isClosed(p);
  const proposalId = myProposalId ?? p.my_proposal_id ?? null;
  const canApply =
    role === "CREATOR" && p.kind === "OPEN_CALL" && p.linked_campaign !== null && !p.is_mine;
  const top = !inThread ? (p.top_comment ?? null) : null;

  const copyLink = () => {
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
            {closed ? (
              <Badge variant="secondary">
                <CircleSlash data-icon="inline-start" />
                {trans("wall.closed.badge")}
              </Badge>
            ) : null}
          </span>
          <span className={mergeClassProp(common.hint, common.row)}>
            {timeAgo(p.created_at)}
            {p.is_mine ? ` · ${trans("wall.byYou")}` : ""} ·{" "}
            {p.audience === "FOLLOWERS" ? (
              <Users className={common.iconSmall} aria-hidden />
            ) : (
              <Globe className={common.iconSmall} aria-hidden />
            )}
            {trans(`wall.audience.${p.audience}`)}
          </span>
        </span>
        <span className={common.row}>
          {inThread && !p.is_mine ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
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
          ) : null}
          <DropdownMenu>
            <DropdownMenuTrigger
              className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
              aria-label={trans("wall.menu.label", { name: p.author.name })}
            >
              <MoreHorizontal aria-hidden />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className={styles.menu}>
              <DropdownMenuItem onSelect={copyLink}>
                <Link2 aria-hidden />
                {trans("wall.menu.copyLink")}
              </DropdownMenuItem>
              {!p.is_mine ? (
                <DropdownMenuItem onSelect={() => onFollow(p, !p.following_author)}>
                  {p.following_author ? <UserMinus aria-hidden /> : <UserPlus aria-hidden />}
                  {trans(p.following_author ? "wall.menu.unfollow" : "wall.menu.follow", {
                    name: p.author.name,
                  })}
                </DropdownMenuItem>
              ) : null}
              {p.is_mine && onRemove ? (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem variant="destructive" onSelect={() => setConfirmDelete(true)}>
                    <Trash2 aria-hidden />
                    {trans("wall.menu.delete")}
                  </DropdownMenuItem>
                </>
              ) : null}
              <DropdownMenuSeparator />
              <p className={mergeClassProp(common.hint, styles.menuNote)}>
                {trans("wall.menu.note")}
              </p>
            </DropdownMenuContent>
          </DropdownMenu>
        </span>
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
            aria-label={trans("wall.like", { count: p.reaction_count })}
            className={mergeClassProp(p.reacted_by_me && styles.reacted)}
            onClick={() => onReact(p, !p.reacted_by_me)}
          >
            <Heart data-icon="inline-start" />
            {p.reaction_count}
          </Button>
          <Link
            to={inThread ? `${thread}#comments` : thread}
            className={buttonVariants({ variant: "ghost", size: "sm" })}
          >
            <MessageCircle data-icon="inline-start" />
            {plural(p.reply_count, "wall.commentsOne", "wall.comments")}
          </Link>
          <Button type="button" size="sm" variant="ghost" onClick={copyLink}>
            {copied ? <Check data-icon="inline-start" /> : <Share2 data-icon="inline-start" />}
            {copied ? trans("wall.copied") : trans("wall.share")}
          </Button>
        </span>
        {canApply && p.linked_campaign ? (
          proposalId ? (
            <Link
              to={paths.dashboard.proposalDetail(proposalId)}
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              {trans("wall.thread.viewProposal")}
              <ArrowRight data-icon="inline-end" />
            </Link>
          ) : closed ? (
            <Button type="button" size="sm" disabled>
              {trans("wall.applyVia")}
              <ArrowRight data-icon="inline-end" />
            </Button>
          ) : (
            <Link
              to={paths.dashboard.opportunityApply(p.linked_campaign.id)}
              className={buttonVariants({ size: "sm" })}
            >
              {trans("wall.applyVia")}
              <ArrowRight data-icon="inline-end" />
            </Link>
          )
        ) : p.is_mine && p.kind === "OPEN_CALL" && !inThread ? (
          <Link to={thread} className={buttonVariants({ variant: "outline", size: "sm" })}>
            {trans("wall.seeResponses")}
            <ArrowRight data-icon="inline-end" />
          </Link>
        ) : null}
      </footer>

      {top ? (
        <Link to={thread} className={styles.topComment}>
          <span
            className={mergeClassProp(
              styles.avatarTiny,
              top.author.role === "BRAND" && styles.avatarBrand,
            )}
            aria-hidden
          >
            {initials(top.author.name)}
          </span>
          <strong>{top.author.name}</strong>
          {top.applied ? (
            <Badge className={common.badgeSuccess}>
              <Check data-icon="inline-start" />
              {trans("wall.thread.applied")}
            </Badge>
          ) : null}
          <span className={styles.topCommentText}>{top.body}</span>
          {p.reply_count > 1 ? (
            <span className={mergeClassProp(common.hint, styles.topCommentMore)}>
              {trans("wall.moreComments", { count: p.reply_count - 1 })}
            </span>
          ) : null}
        </Link>
      ) : null}

      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{trans("wall.delete.title")}</AlertDialogTitle>
            <AlertDialogDescription>{trans("wall.delete.body")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{trans("wall.delete.keep")}</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => onRemove?.(p)}>
              {trans("wall.delete.confirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </article>
  );
}
