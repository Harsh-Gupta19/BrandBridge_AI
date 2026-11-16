import {
  ArrowLeft,
  ArrowRight,
  Check,
  ExternalLink,
  FileText,
  Handshake,
  Megaphone,
  MessageCircle,
  Scale,
  Send,
  UserPlus,
  Users,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useAuthStore } from "@/features/auth/authStore";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { CampaignStatus } from "@/services/Campaigns/types";
import { wallService } from "@/services/Wall/wallService";
import type { WallThread } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { DualScore, MatchBadge } from "../campaigns/discovery/DualScore";
import { compactNumber, initials, percent } from "../campaigns/discovery/format";
import { LinkedCampaignCard } from "./LinkedCampaignCard";
import { PostCard } from "./PostCard";
import styles from "./WallThreadPage.module.scss";
import { shortDate } from "./wallFormat";

type Action = "comment" | "react" | "follow" | "remove";

// F02 · One post opened: the post, the campaign it links to with my match, the comments with
// who already applied, an About card and other open calls. The author of an open call also
// sees who responded (F04). A brand can invite the author of a creator's post.
export function WallThreadPage() {
  const { id = "" } = useParams();
  const { navigateTo } = useAppNavigate();
  const role = useAuthStore((state) => state.activeRole);
  const [data, setData] = useState<WallThread>();
  const [reply, setReply] = useState("");
  const load = useApi((signal) => wallService.thread(signal, id), {
    immediate: true,
    onSuccess: setData,
  });
  const act = useApi<unknown, [Action, boolean?]>(async (signal, action, on) => {
    if (!data) return wallService.thread(signal, id);
    switch (action) {
      case "comment": {
        const next = await wallService.comment(signal, id, reply.trim());
        setData(next.data);
        setReply("");
        return next;
      }
      case "react": {
        const post = await wallService.react(signal, id, on ?? true);
        setData({ ...data, post: post.data });
        return post;
      }
      case "follow": {
        const author = data.post.author;
        const result = await wallService.follow(signal, author.profile_id, author.role, on ?? true);
        setData({ ...data, post: { ...data.post, following_author: result.data.following } });
        return result;
      }
      default: {
        const removed = await wallService.remove(signal, id);
        navigateTo(paths.dashboard.wall);
        return removed;
      }
    }
  });

  if (load.error) return <ErrorScreen error={load.error} onRetry={() => void load.execute()} />;
  if (!data) return <PageLoader />;
  const { post, comments, my_match: match, author_about: about } = data;
  const c = post.linked_campaign;
  const isCreator = role === "CREATOR";
  const appliedCount = comments.filter((x) => x.applied).length;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("wall.title"), to: paths.dashboard.wall },
              { label: trans(`wall.tabs.${post.kind}`) },
              { label: post.author.name },
            ]}
          />
          <h1 className={common.pageTitle}>
            {trans(`wall.thread.title.${post.kind}`, { name: post.author.name })}
          </h1>
        </div>
        <Link to={paths.dashboard.wall} className={buttonVariants({ variant: "ghost" })}>
          <ArrowLeft data-icon="inline-start" />
          {trans("wall.back")}
        </Link>
      </header>

      <div className={styles.columns}>
        <div className={common.stack}>
          <PostCard
            post={post}
            busy={act.isLoading}
            inThread
            onReact={(_, on) => void act.execute("react", on)}
            onFollow={(_, on) => void act.execute("follow", on)}
            onRemove={() => void act.execute("remove")}
          />

          {c ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitleWithIcon}>
                  <Megaphone className={common.iconMuted} aria-hidden />
                  {trans("wall.thread.campaignTitle")}
                </CardTitle>
                <CardDescription>
                  {c.ends_on
                    ? trans("wall.thread.campaignBody", { date: shortDate(c.ends_on) })
                    : trans("wall.thread.campaignBodyOpen")}
                </CardDescription>
              </CardHeader>
              <CardContent className={common.stack}>
                <LinkedCampaignCard campaign={c} />
                <div className={styles.matchRow}>
                  {match ? (
                    <span className={styles.matchSide}>
                      <MatchBadge value={match.reciprocal} />
                      <DualScore
                        brand={match.brand_side}
                        creator={match.creator_side}
                        brandLabel={trans("wall.thread.forThem", { name: c.brand_name })}
                        creatorLabel={trans("wall.thread.forYou")}
                      />
                    </span>
                  ) : (
                    <span className={common.hint}>
                      {isCreator ? trans("wall.thread.noMatch") : ""}
                    </span>
                  )}
                  {isCreator ? (
                    <span className={common.rowWrap}>
                      <Link
                        to={paths.dashboard.opportunityDetail(c.id)}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        <ExternalLink data-icon="inline-start" />
                        {trans("wall.thread.viewCampaign")}
                      </Link>
                      {data.my_proposal_id ? (
                        <Link
                          to={paths.dashboard.proposalDetail(data.my_proposal_id)}
                          className={buttonVariants({ size: "sm" })}
                        >
                          {trans("wall.thread.viewProposal")}
                          <ArrowRight data-icon="inline-end" />
                        </Link>
                      ) : (
                        <Link
                          to={paths.dashboard.opportunityApply(c.id)}
                          className={buttonVariants({ size: "sm" })}
                        >
                          {trans("wall.applyVia")}
                          <ArrowRight data-icon="inline-end" />
                        </Link>
                      )}
                    </span>
                  ) : post.is_mine ? (
                    <Link
                      to={paths.dashboard.campaignRecommendations(c.id)}
                      className={buttonVariants({ variant: "outline", size: "sm" })}
                    >
                      {trans("wall.thread.discover")}
                    </Link>
                  ) : null}
                </div>
                <p className={common.hint}>{trans("wall.thread.applyNote")}</p>
              </CardContent>
            </Card>
          ) : null}

          {post.is_mine && post.kind === "OPEN_CALL" ? <ResponsesCard postId={post.id} /> : null}

          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitleWithIcon}>
                <MessageCircle className={common.iconMuted} aria-hidden />
                {trans("wall.thread.commentsTitle")}
              </CardTitle>
              <CardDescription>
                {trans("wall.thread.commentsCount", { n: comments.length })}
                {appliedCount ? ` · ${trans("wall.thread.appliedCount", { n: appliedCount })}` : ""}
              </CardDescription>
            </CardHeader>
            <CardContent className={common.stack}>
              {comments.length ? (
                <ul className={styles.comments}>
                  {comments.map((cm) => {
                    const fromAuthor = cm.author.profile_id === post.author.profile_id;
                    return (
                      <li
                        key={cm.id}
                        className={mergeClassProp(
                          styles.comment,
                          fromAuthor && styles.commentAuthor,
                        )}
                      >
                        <span
                          className={mergeClassProp(
                            styles.avatar,
                            cm.author.role === "BRAND" && styles.avatarBrand,
                          )}
                          aria-hidden
                        >
                          {initials(cm.author.name)}
                        </span>
                        <div className={styles.commentBody}>
                          <span className={styles.commentHead}>
                            <strong>{cm.author.name}</strong>
                            <Badge variant="outline">
                              {trans(`proposals.side.${cm.author.role}`)}
                            </Badge>
                            {cm.applied ? (
                              <Badge className={common.badgeSuccess}>
                                <Check data-icon="inline-start" />
                                {trans("wall.thread.applied")}
                              </Badge>
                            ) : null}
                            <span className={common.hint}>{timeAgo(cm.created_at)}</span>
                          </span>
                          <p className={styles.commentText}>{cm.body}</p>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className={common.hint}>{trans("wall.noReplies")}</p>
              )}
              <form
                className={styles.replyForm}
                onSubmit={(event) => {
                  event.preventDefault();
                  if (reply.trim()) void act.execute("comment");
                }}
              >
                <Input
                  value={reply}
                  onChange={(event) => setReply(event.target.value)}
                  placeholder={trans("wall.replyPlaceholder")}
                  aria-label={trans("wall.replyPlaceholder")}
                  maxLength={1000}
                />
                <Button type="submit" disabled={act.isLoading || !reply.trim()}>
                  {act.isLoading ? (
                    <Spinner data-icon="inline-start" />
                  ) : (
                    <Send data-icon="inline-start" />
                  )}
                  {trans("wall.reply")}
                </Button>
              </form>
              <p className={common.hint}>{trans("wall.thread.publicNote")}</p>
            </CardContent>
          </Card>
        </div>

        <aside className={common.stack}>
          {about ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("wall.thread.about", { name: about.name })}
                </CardTitle>
              </CardHeader>
              <CardContent className={common.stackSmall}>
                <div className={styles.aboutHead}>
                  <span
                    className={mergeClassProp(
                      styles.avatarLarge,
                      about.role === "BRAND" && styles.avatarBrand,
                    )}
                    aria-hidden
                  >
                    {initials(about.name)}
                  </span>
                  <span className={common.textColumn}>
                    <strong>{about.name}</strong>
                    <span className={common.hint}>
                      {[about.subtitle, about.city, about.website?.replace(/^https?:\/\//, "")]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                </div>
                {about.description ? <p className={common.mutedText}>{about.description}</p> : null}
                <div className={styles.aboutStats}>
                  <Stat
                    label={trans("wall.thread.followers")}
                    value={compactNumber(about.followers)}
                  />
                  <Stat label={trans("wall.thread.posts")} value={String(about.posts)} />
                  {about.payment_terms_days ? (
                    <Stat
                      label={trans("wall.thread.paysIn")}
                      value={trans("wall.thread.days", { n: about.payment_terms_days })}
                    />
                  ) : null}
                </div>
                {!post.is_mine ? (
                  <Button
                    type="button"
                    size="sm"
                    variant={post.following_author ? "secondary" : "outline"}
                    disabled={act.isLoading}
                    onClick={() => void act.execute("follow", !post.following_author)}
                  >
                    {post.following_author ? (
                      <Check data-icon="inline-start" />
                    ) : (
                      <UserPlus data-icon="inline-start" />
                    )}
                    {post.following_author ? trans("wall.following") : trans("wall.follow")}
                  </Button>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {role === "BRAND" && post.author.role === "CREATOR" && !post.is_mine ? (
            <InviteCard postId={post.id} name={post.author.name} />
          ) : null}

          {data.other_open_calls.length ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <CardTitle className={common.cardTitle}>
                  {trans("wall.thread.otherCalls")}
                </CardTitle>
                {isCreator ? (
                  <CardDescription>{trans("wall.thread.otherCallsBody")}</CardDescription>
                ) : null}
              </CardHeader>
              <CardContent className={styles.otherCalls}>
                {data.other_open_calls.map((o) => (
                  <Link
                    key={o.post_id}
                    to={paths.dashboard.wallPost(o.post_id)}
                    className={styles.otherCall}
                  >
                    <span className={common.textColumn}>
                      <strong>{o.campaign.title}</strong>
                      <span className={common.hint}>
                        {[
                          o.campaign.brand_name,
                          o.campaign.starts_on || o.campaign.ends_on
                            ? `${shortDate(o.campaign.starts_on)} – ${shortDate(o.campaign.ends_on)}`
                            : null,
                          o.campaign.max_rate_inr !== null
                            ? trans("wall.linked.upTo", {
                                amount: formatCurrency(o.campaign.max_rate_inr),
                              })
                            : null,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </span>
                    {o.my_match !== null ? (
                      <Badge className={styles.matchBadge}>{percent(o.my_match)}</Badge>
                    ) : null}
                  </Link>
                ))}
              </CardContent>
            </Card>
          ) : null}

          <p className={mergeClassProp(common.hint, styles.note)}>
            <Scale className={common.iconSmall} aria-hidden />
            {trans("wall.thread.neverChanges")}
          </p>
        </aside>
      </div>
    </section>
  );
}

// F04 · Responses to my open call: who applied through the linked campaign or commented.
function ResponsesCard({ postId }: { postId: string }) {
  const [filter, setFilter] = useState<"all" | "applied" | "commented">("all");
  const responses = useApi((signal) => wallService.responses(signal, postId), { immediate: true });
  const r = responses.data;
  const rows = (r?.items ?? []).filter((x) =>
    filter === "applied" ? x.applied : filter === "commented" ? !x.applied : true,
  );
  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.cardHeadRow}>
        <div className={common.stackSmall}>
          <CardTitle className={common.cardTitleWithIcon}>
            <Users className={common.iconMuted} aria-hidden />
            {trans("wall.responses.title")}
          </CardTitle>
          <CardDescription>{trans("wall.responses.body")}</CardDescription>
        </div>
        <Link
          to={paths.dashboard.proposals}
          className={buttonVariants({ variant: "outline", size: "sm" })}
        >
          {trans("wall.responses.openProposals")}
        </Link>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        {r ? (
          <>
            <span className={common.rowWrap}>
              {(["all", "applied", "commented"] as const).map((f) => (
                <Button
                  key={f}
                  type="button"
                  size="sm"
                  variant={filter === f ? "default" : "outline"}
                  onClick={() => setFilter(f)}
                >
                  {trans(`wall.responses.filter.${f}`, {
                    n:
                      f === "all" ? r.items.length : f === "applied" ? r.applied : r.commented_only,
                  })}
                </Button>
              ))}
            </span>
            {rows.length ? (
              <div className={styles.responses} role="table">
                <div className={mergeClassProp(styles.responseRow, styles.responseHead)} role="row">
                  <span role="columnheader">{trans("wall.responses.columns.creator")}</span>
                  <span role="columnheader">{trans("wall.responses.columns.response")}</span>
                  <span role="columnheader">{trans("wall.responses.columns.match")}</span>
                  <span role="columnheader">{trans("wall.responses.columns.latest")}</span>
                  <span role="columnheader" />
                </div>
                {rows.map((x) => (
                  <div key={x.creator_id} className={styles.responseRow} role="row">
                    <span role="cell" className={common.textColumn}>
                      <strong>{x.name}</strong>
                      <span className={common.hint}>
                        {[x.city, x.languages.join(", ")].filter(Boolean).join(" · ")}
                      </span>
                    </span>
                    <span role="cell" className={common.rowWrap}>
                      {x.applied ? (
                        <Badge className={common.badgeSuccess}>
                          <Check data-icon="inline-start" />
                          {trans("wall.thread.applied")}
                        </Badge>
                      ) : null}
                      {x.commented ? (
                        <Badge variant="outline">
                          <MessageCircle data-icon="inline-start" />
                          {trans("wall.responses.commented")}
                        </Badge>
                      ) : null}
                    </span>
                    <span role="cell">
                      {x.match !== null ? (
                        <MatchBadge value={x.match} />
                      ) : (
                        <span className={common.hint}>—</span>
                      )}
                    </span>
                    <span role="cell" className={common.hint}>
                      {timeAgo(x.latest_at)}
                    </span>
                    <span role="cell" className={common.rowWrap}>
                      {x.proposal_id ? (
                        <Link
                          to={paths.dashboard.proposalDetail(x.proposal_id)}
                          className={buttonVariants({ variant: "outline", size: "sm" })}
                        >
                          <FileText data-icon="inline-start" />
                          {trans("wall.responses.viewProposal")}
                        </Link>
                      ) : r.campaign_id ? (
                        <Link
                          to={paths.dashboard.campaignInvite(r.campaign_id, [x.creator_id])}
                          className={buttonVariants({ size: "sm" })}
                        >
                          <Send data-icon="inline-start" />
                          {trans("wall.responses.invite")}
                        </Link>
                      ) : null}
                      <Link
                        to={
                          r.campaign_id
                            ? paths.dashboard.creatorDetailFor(x.creator_id, r.campaign_id)
                            : paths.dashboard.creatorDetail(x.creator_id)
                        }
                        className={buttonVariants({ variant: "ghost", size: "sm" })}
                      >
                        {trans("wall.responses.profile")}
                      </Link>
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className={common.hint}>{trans("wall.responses.empty")}</p>
            )}
            <p className={mergeClassProp(common.hint, styles.note)}>
              <Scale className={common.iconSmall} aria-hidden />
              {trans("wall.responses.note")}
            </p>
          </>
        ) : (
          <Spinner />
        )}
      </CardContent>
    </Card>
  );
}

// A brand invites the author of a creator's post to one of its live campaigns.
function InviteCard({ postId, name }: { postId: string; name: string }) {
  const { navigateTo } = useAppNavigate();
  const [campaignId, setCampaignId] = useState("");
  const [message, setMessage] = useState("");
  const [amount, setAmount] = useState("");
  const campaigns = useApi((signal) => campaignService.listMine(signal, CampaignStatus.Published), {
    immediate: true,
  });
  const send = useApi(
    (signal) =>
      wallService.toProposal(signal, postId, {
        campaign_id: campaignId,
        message: message.trim() || null,
        amount: amount ? Number(amount) : null,
      }),
    { onSuccess: (p) => navigateTo(paths.dashboard.proposalDetail(p.id)) },
  );
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Handshake className={common.iconMuted} aria-hidden />
          {trans("wall.invite.title", { name })}
        </CardTitle>
        <CardDescription>{trans("wall.invite.body")}</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          className={common.stackSmall}
          onSubmit={(event) => {
            event.preventDefault();
            if (campaignId) void send.execute();
          }}
        >
          <Select value={campaignId} onValueChange={setCampaignId}>
            <SelectTrigger aria-label={trans("wall.invite.campaign")}>
              <SelectValue placeholder={trans("wall.invite.campaign")} />
            </SelectTrigger>
            <SelectContent>
              {(campaigns.data ?? []).map((c) => (
                <SelectItem key={c.id} value={c.id}>
                  {c.title}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            rows={3}
            maxLength={2000}
            placeholder={trans("wall.invite.message")}
            aria-label={trans("wall.invite.message")}
          />
          <Input
            type="number"
            min={0}
            step={100}
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder={trans("wall.invite.amount")}
            aria-label={trans("wall.invite.amount")}
          />
          {send.error ? (
            <Alert variant="destructive">
              <AlertDescription>{send.error.message}</AlertDescription>
            </Alert>
          ) : null}
          <Button type="submit" disabled={!campaignId || send.isLoading}>
            {send.isLoading ? (
              <Spinner data-icon="inline-start" />
            ) : (
              <Send data-icon="inline-start" />
            )}
            {trans("wall.invite.send")}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <span className={styles.stat}>
      <span className={common.hint}>{label}</span>
      <strong className={common.numeric}>{value}</strong>
    </span>
  );
}

export { WallThreadPage as Component };
