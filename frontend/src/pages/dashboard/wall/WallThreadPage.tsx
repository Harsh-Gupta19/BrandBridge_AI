import {
  ArrowLeft,
  ArrowRight,
  Building2,
  Check,
  CircleSlash,
  CircleUser,
  ExternalLink,
  FilePen,
  Handshake,
  Link2,
  Scale,
  Send,
  Trash2,
  UserPlus,
} from "lucide-react";
import { useEffect, useState } from "react";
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
import type { WallResponses, WallThread } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";
import { plural } from "@/utils/plural";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { DualScore, MatchBadge } from "../campaigns/discovery/DualScore";
import { compactNumber, initials } from "../campaigns/discovery/format";
import { deliverableLabel } from "../proposals/deliverables";
import { PostCard } from "./PostCard";
import { ResponsesCard } from "./ResponsesCard";
import styles from "./WallThreadPage.module.scss";
import { campaignLanguages, campaignWindow, isClosed, shortDate } from "./wallFormat";

type Action = "comment" | "react" | "follow" | "remove";
type Order = "oldest" | "newest";
// The feed tab each kind is listed under; questions and tips are only in All.
const TAB_OF = { OPEN_CALL: "OPEN_CALL", RESULT: "RESULT", IDEA: "IDEA" } as const;

// F02 · One post opened: the post, the campaign it links to with my match, the comments with
// who already applied, an About card and other open calls. The author of an open call also
// sees who responded (F04). A brand can invite the author of a creator's post. A closed open
// call says so and no longer offers Apply; my own draft or removed post shows a notice instead
// of the thread.
export function WallThreadPage() {
  const { id = "" } = useParams();
  const { navigateTo } = useAppNavigate();
  const role = useAuthStore((state) => state.activeRole);
  const [data, setData] = useState<WallThread>();
  const [reply, setReply] = useState("");
  const [order, setOrder] = useState<Order>("oldest");
  const [responses, setResponses] = useState<WallResponses>();
  const load = useApi((signal) => wallService.thread(signal, id), { onSuccess: setData });
  const { execute: loadThread } = load;
  // The same page component serves every post: reload when the id in the URL changes.
  useEffect(() => {
    setData(undefined);
    setResponses(undefined);
    void loadThread();
  }, [id, loadThread]);
  const mineOpenCall = Boolean(data?.post.is_mine && data.post.kind === "OPEN_CALL");
  const who = useApi((signal) => wallService.responses(signal, id), { onSuccess: setResponses });
  const { execute: loadResponses } = who;
  const commentCount = data?.comments.length;
  useEffect(() => {
    if (mineOpenCall) void loadResponses();
  }, [mineOpenCall, commentCount, loadResponses]);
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
  const closed = isClosed(post);
  const live = post.status === "PUBLISHED" || post.status === "CLOSED";
  const ordered = order === "newest" ? [...comments].reverse() : comments;
  const tab = TAB_OF[post.kind as keyof typeof TAB_OF];
  const terms: [string, string][] = c
    ? (
        [
          [trans("wall.linked.window"), campaignWindow(c)],
          [
            trans("wall.linked.pay"),
            c.max_rate_inr !== null
              ? trans("wall.linked.upTo", { amount: formatCurrency(c.max_rate_inr) })
              : "",
          ],
          [
            trans("wall.linked.deliverables"),
            c.content_types.map((d) => deliverableLabel(d)).join(" + "),
          ],
          [
            trans("wall.linked.who"),
            [c.geographies.join(", "), campaignLanguages(c)].filter(Boolean).join(" · "),
          ],
          [trans("wall.linked.claims"), c.constraints.join("; ")],
          [
            trans("wall.linked.exclusivityLabel"),
            c.exclusivity_days
              ? trans("wall.linked.exclusivity", {
                  days: c.exclusivity_days,
                  scope: c.exclusivity_scope || trans("proposals.detail.competitors"),
                })
              : "",
          ],
          [
            trans("wall.linked.payment"),
            about?.role === "BRAND" && about.payment_terms_days
              ? trans("wall.linked.paymentWithin", { n: about.payment_terms_days })
              : "",
          ],
        ] as [string, string][]
      ).filter(([, value]) => value)
    : [];
  // Where "profile" leads: a brand's page for creators (through its campaign), or the
  // creator's profile for a brand.
  const profileLink =
    about?.role === "BRAND" && isCreator && c
      ? { to: paths.dashboard.brandPublic(about.profile_id), label: trans("wall.thread.brandProfile") }
      : about?.role === "CREATOR" && role === "BRAND" && !post.is_mine
        ? {
            to: paths.dashboard.creatorDetail(about.profile_id),
            label: trans("wall.thread.creatorProfile"),
          }
        : null;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("wall.title"), to: paths.dashboard.wall },
              tab
                ? { label: trans(`wall.tabs.${tab}`), to: paths.dashboard.wallTab(tab) }
                : { label: trans(`wall.kinds.${post.kind}`) },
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
          {post.status === "REMOVED" ? (
            <Card className={common.cardRoomy}>
              <CardContent className={styles.tombstone}>
                <Trash2 className={common.iconMuted} aria-hidden />
                <p className={common.mutedText}>{trans("wall.thread.removed")}</p>
              </CardContent>
            </Card>
          ) : (
            <PostCard
              post={post}
              busy={act.isLoading}
              inThread
              myProposalId={data.my_proposal_id}
              onReact={(_, on) => void act.execute("react", on)}
              onFollow={(_, on) => void act.execute("follow", on)}
              onRemove={() => void act.execute("remove")}
            />
          )}

          {post.status === "DRAFT" ? (
            <Alert>
              <FilePen aria-hidden />
              <AlertDescription className={styles.noticeRow}>
                {trans("wall.thread.draft")}
                <Link
                  to={paths.dashboard.wallNewPost(post.id)}
                  className={buttonVariants({ variant: "outline", size: "sm" })}
                >
                  {trans("wall.activity.continueEditing")}
                </Link>
              </AlertDescription>
            </Alert>
          ) : null}

          {closed ? (
            <Alert>
              <CircleSlash aria-hidden />
              <AlertDescription>
                {trans(
                  post.status === "CLOSED" ? "wall.closed.byAuthor" : "wall.closed.byCampaign",
                )}
              </AlertDescription>
            </Alert>
          ) : null}

          {c ? (
            <Card className={common.cardRoomy}>
              <CardHeader>
                <div className={styles.cardHeadRow}>
                  <CardTitle className={common.cardTitle}>{c.title}</CardTitle>
                  <Badge className={styles.linkedBadge}>
                    <Link2 data-icon="inline-start" />
                    {trans("wall.linked.badge")}
                  </Badge>
                </div>
                <CardDescription>
                  {c.ends_on
                    ? trans("wall.thread.campaignBody", { date: shortDate(c.ends_on) })
                    : trans("wall.thread.campaignBodyOpen")}
                </CardDescription>
              </CardHeader>
              <CardContent className={common.stack}>
                {terms.length ? (
                  <dl className={styles.terms}>
                    {terms.map(([label, value]) => (
                      <div key={label} className={styles.term}>
                        <dt className={common.hint}>{label}</dt>
                        <dd>{value}</dd>
                      </div>
                    ))}
                  </dl>
                ) : null}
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
                        to={
                          match?.creator_id
                            ? paths.dashboard.opportunityDetail(c.id, match.creator_id)
                            : paths.dashboard.opportunityApply(c.id)
                        }
                        className={buttonVariants({ variant: "outline" })}
                      >
                        <ExternalLink data-icon="inline-start" />
                        {trans("wall.thread.viewCampaign")}
                      </Link>
                      {data.my_proposal_id ? (
                        <Link
                          to={paths.dashboard.proposalDetail(data.my_proposal_id)}
                          className={buttonVariants()}
                        >
                          {trans("wall.thread.viewProposal")}
                          <ArrowRight data-icon="inline-end" />
                        </Link>
                      ) : closed ? (
                        <Button type="button" disabled>
                          {trans("wall.applyVia")}
                          <ArrowRight data-icon="inline-end" />
                        </Button>
                      ) : (
                        <Link
                          to={paths.dashboard.opportunityApply(c.id)}
                          className={buttonVariants()}
                        >
                          {trans("wall.applyVia")}
                          <ArrowRight data-icon="inline-end" />
                        </Link>
                      )}
                    </span>
                  ) : post.is_mine ? (
                    <span className={common.rowWrap}>
                      <Link
                        to={paths.dashboard.campaignDetail(c.id)}
                        className={buttonVariants({ variant: "outline" })}
                      >
                        <ExternalLink data-icon="inline-start" />
                        {trans("wall.thread.viewCampaign")}
                      </Link>
                      <Link
                        to={paths.dashboard.campaignRecommendations(c.id)}
                        className={buttonVariants({ variant: "outline" })}
                      >
                        {trans("wall.thread.discover")}
                      </Link>
                    </span>
                  ) : null}
                </div>
                {isCreator ? (
                  <p className={common.hint}>
                    {trans(
                      data.my_proposal_id ? "wall.thread.appliedNote" : "wall.thread.applyNote",
                    )}
                  </p>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {mineOpenCall && live ? <ResponsesCard responses={responses} /> : null}

          {live ? (
            <Card className={common.cardRoomy} id="comments">
              <CardHeader className={styles.cardHeadRow}>
                <div className={common.stackTight}>
                  <CardTitle className={common.cardTitle}>
                    {trans("wall.thread.commentsTitle")}
                  </CardTitle>
                  <CardDescription>
                    {plural(comments.length, "wall.commentsOne", "wall.comments")}
                    {appliedCount
                      ? ` · ${trans("wall.thread.appliedCount", { n: appliedCount })}`
                      : ""}
                  </CardDescription>
                </div>
                {comments.length > 1 ? (
                  <Select value={order} onValueChange={(value) => setOrder(value as Order)}>
                    <SelectTrigger aria-label={trans("wall.thread.order.label")}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="oldest">{trans("wall.thread.order.oldest")}</SelectItem>
                      <SelectItem value="newest">{trans("wall.thread.order.newest")}</SelectItem>
                    </SelectContent>
                  </Select>
                ) : null}
              </CardHeader>
              <CardContent className={common.stack}>
                {comments.length ? (
                  <ul className={styles.comments}>
                    {ordered.map((cm) => {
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
                {act.error ? (
                  <Alert variant="destructive">
                    <AlertDescription>{act.error.message}</AlertDescription>
                  </Alert>
                ) : null}
                <p className={common.hint}>{trans("wall.thread.publicNote")}</p>
              </CardContent>
            </Card>
          ) : null}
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
                {!post.is_mine || profileLink ? (
                  <div className={styles.aboutActions}>
                    {!post.is_mine ? (
                      <Button
                        type="button"
                        variant="outline"
                        disabled={act.isLoading}
                        aria-pressed={post.following_author}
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
                    {profileLink ? (
                      <Link to={profileLink.to} className={buttonVariants({ variant: "outline" })}>
                        {about.role === "BRAND" ? (
                          <Building2 data-icon="inline-start" />
                        ) : (
                          <CircleUser data-icon="inline-start" />
                        )}
                        {profileLink.label}
                      </Link>
                    ) : null}
                  </div>
                ) : null}
              </CardContent>
            </Card>
          ) : null}

          {role === "BRAND" && post.author.role === "CREATOR" && !post.is_mine && live ? (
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
                          campaignWindow(o.campaign) || null,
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
                    {o.my_match !== null ? <MatchBadge value={o.my_match} /> : null}
                  </Link>
                ))}
                <Link to={paths.dashboard.wallTab("OPEN_CALL")} className={styles.seeAll}>
                  {trans("wall.thread.seeAllCalls")}
                  <ArrowRight className={common.iconSmall} aria-hidden />
                </Link>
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
