import { CircleDot, CircleSlash, ExternalLink, Globe, MessageCircle, Users } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";
import type { WallPost, WallResponses } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { initials } from "../campaigns/discovery/format";
import { LinkedCampaignCard } from "./LinkedCampaignCard";
import styles from "./MyOpenCallCard.module.scss";
import { isClosed, KIND_ICON, shortDate } from "./wallFormat";

interface Props {
  post: WallPost;
  responses: WallResponses | undefined;
  busy: boolean;
  error?: string;
  /** Close the open call, or reopen it. The campaign itself is not touched. */
  onClose: (closed: boolean) => void;
}

// F04 · The brand's own open call on its Wall: live or closed, the campaign it links to, what
// it got so far (reactions, comments, applications), and Close / View campaign.
export function MyOpenCallCard({ post: p, responses: r, busy, error, onClose }: Props) {
  const Kind = KIND_ICON[p.kind];
  const c = p.linked_campaign;
  const closed = isClosed(p);
  const closedByMe = p.status === "CLOSED";
  const thread = paths.dashboard.wallPost(p.id);

  return (
    <article className={styles.card}>
      <header className={styles.head}>
        <span className={styles.avatar} aria-hidden>
          {initials(p.author.name)}
        </span>
        <span className={common.textColumn}>
          <span className={styles.authorLine}>
            <strong>{p.author.name}</strong>
            <Badge variant="outline">{trans(`proposals.side.${p.author.role}`)}</Badge>
            <Badge className={styles.kind}>
              <Kind data-icon="inline-start" />
              {trans(`wall.kinds.${p.kind}`)}
            </Badge>
          </span>
          <span className={mergeClassProp(common.hint, common.row)}>
            {timeAgo(p.created_at)} · {trans("wall.byYou")} ·{" "}
            {p.audience === "FOLLOWERS" ? (
              <Users className={common.iconSmall} aria-hidden />
            ) : (
              <Globe className={common.iconSmall} aria-hidden />
            )}
            {trans(`wall.audience.${p.audience}`)}
          </span>
        </span>
        {closed ? (
          <Badge variant="secondary">
            <CircleSlash data-icon="inline-start" />
            {trans(closedByMe ? "wall.closed.badge" : "wall.closed.campaignBadge")}
          </Badge>
        ) : (
          <Badge className={common.badgeSuccess}>
            <CircleDot data-icon="inline-start" />
            {c?.ends_on
              ? trans("wall.mine.liveUntil", { date: shortDate(c.ends_on) })
              : trans("wall.mine.live")}
          </Badge>
        )}
      </header>

      <Link to={thread} className={styles.body}>
        {p.body}
      </Link>

      {c ? <LinkedCampaignCard campaign={c} /> : null}

      <dl className={styles.stats}>
        <div className={styles.stat}>
          <dt className={common.hint}>{trans("wall.mine.reactions")}</dt>
          <dd className={styles.statValue}>{p.reaction_count}</dd>
        </div>
        <div className={styles.stat}>
          <dt className={common.hint}>{trans("wall.mine.comments")}</dt>
          <dd className={styles.statValue}>{p.reply_count}</dd>
        </div>
        <div className={mergeClassProp(styles.stat, styles.statApplied)}>
          <dt className={common.hint}>{trans("wall.mine.applied")}</dt>
          <dd className={styles.statValue}>
            {r ? r.applied : "—"}
            {r ? (
              <span className={styles.statNote}>
                {trans("wall.mine.matchWell", { n: r.strong })}
              </span>
            ) : null}
          </dd>
        </div>
      </dl>

      {error ? (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      ) : null}

      <footer className={styles.actions}>
        <span className={common.rowWrap}>
          <Link to={thread} className={buttonVariants({ variant: "ghost", size: "sm" })}>
            <MessageCircle data-icon="inline-start" />
            {trans("wall.mine.openPost")}
          </Link>
          {closedByMe || !closed ? (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => onClose(!closedByMe)}
            >
              {busy ? (
                <Spinner data-icon="inline-start" />
              ) : (
                <CircleSlash data-icon="inline-start" />
              )}
              {trans(closedByMe ? "wall.mine.reopen" : "wall.mine.close")}
            </Button>
          ) : null}
        </span>
        {c ? (
          <Link
            to={paths.dashboard.campaignDetail(c.id)}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            <ExternalLink data-icon="inline-start" />
            {trans("wall.thread.viewCampaign")}
          </Link>
        ) : null}
      </footer>
    </article>
  );
}
