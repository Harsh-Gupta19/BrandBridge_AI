import {
  Activity,
  BarChart3,
  Check,
  FileText,
  Hash,
  Info,
  Lightbulb,
  Plus,
  Scale,
  ShieldCheck,
  UserPlus,
  Eye,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { wallService } from "@/services/Wall/wallService";
import type { PostKind, ProfileCard, WallPost } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { initials } from "../campaigns/discovery/format";
import { NewPostDialog } from "./NewPostDialog";
import { PostCard } from "./PostCard";
import styles from "./WallPage.module.scss";
import { KIND_ICON } from "./wallFormat";

type Tab = "ALL" | PostKind | "FOLLOWING";
const TABS: Tab[] = ["ALL", "OPEN_CALL", "RESULT", "IDEA", "QUESTION", "FOLLOWING"];
type Action = "react" | "follow" | "remove";

// F01 · Wall feed (creator) and F04 · Wall (brand): filter tabs with counts, a composer that
// opens the full post dialog, the posts, and a side column on how the Wall works, who I follow,
// topics this week and people to follow. A brand's composer starts at "Open call".
export function WallPage() {
  const [tab, setTab] = useState<Tab>("ALL");
  const [topic, setTopic] = useState<string | null>(null);
  const [items, setItems] = useState<WallPost[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [dialogKind, setDialogKind] = useState<PostKind | null>(null);

  const kind = tab === "ALL" || tab === "FOLLOWING" ? undefined : tab;
  const following = tab === "FOLLOWING";
  const feed = useApi(
    (signal, next?: string) =>
      wallService.feed(signal, { kind, following, topic: topic ?? undefined, cursor: next }),
    {
      onSuccess: (data, response) => {
        const appended = Boolean(response.config.params?.cursor);
        setItems((prev) => (appended ? [...prev, ...data.items] : data.items));
        setCursor(data.next_cursor);
      },
    },
  );
  const sidebar = useApi((signal) => wallService.sidebar(signal), { immediate: true });
  const { execute: loadFeed } = feed;
  useEffect(() => {
    void loadFeed();
  }, [loadFeed, tab, topic]);

  const replace = useCallback(
    (post: WallPost) => setItems((prev) => prev.map((p) => (p.id === post.id ? post : p))),
    [],
  );
  const act = useApi<unknown, [Action, WallPost, boolean?]>(async (signal, action, post, on) => {
    if (action === "react") {
      const updated = await wallService.react(signal, post.id, on ?? true);
      replace(updated.data);
      return updated;
    }
    if (action === "follow") {
      const author = post.author;
      const result = await wallService.follow(signal, author.profile_id, author.role, on ?? true);
      setItems((prev) =>
        prev.map((p) =>
          p.author.profile_id === author.profile_id
            ? { ...p, following_author: result.data.following }
            : p,
        ),
      );
      void sidebar.execute();
      return result;
    }
    const removed = await wallService.remove(signal, post.id);
    setItems((prev) => prev.filter((p) => p.id !== post.id));
    return removed;
  });
  const followCard = useApi<unknown, [ProfileCard]>(async (signal, card) => {
    const result = await wallService.follow(signal, card.profile_id, card.role, !card.following);
    void sidebar.execute();
    return result;
  });

  const me = feed.data?.me ?? null;
  const isBrand = me?.role === "BRAND";
  const counts = useMemo(() => feed.data?.counts ?? {}, [feed.data]);
  const total = useMemo(() => Object.values(counts).reduce((a, b) => a + (b ?? 0), 0), [counts]);
  const myOpenCall = items.find((p) => p.is_mine && p.kind === "OPEN_CALL") ?? null;

  if (feed.error && !items.length)
    return <ErrorScreen error={feed.error} onRetry={() => void feed.execute()} />;
  if (!feed.data && !items.length) return <PageLoader />;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <h1 className={common.pageTitle}>{trans("wall.title")}</h1>
          <p className={common.pageDescription}>
            {trans(isBrand ? "wall.descriptionBrand" : "wall.description")}
          </p>
        </div>
        <div className={common.rowWrap}>
          <Link to={paths.dashboard.wallMe} className={buttonVariants({ variant: "outline" })}>
            <Activity data-icon="inline-start" />
            {trans(isBrand ? "wall.myPosts" : "wall.myActivity")}
          </Link>
          {me ? (
            <Button type="button" onClick={() => setDialogKind(isBrand ? "OPEN_CALL" : "IDEA")}>
              <Plus data-icon="inline-start" />
              {trans("wall.newPost")}
            </Button>
          ) : null}
        </div>
      </header>

      <div className={styles.columns}>
        <div className={common.stack}>
          <div className={styles.toolbar}>
            <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
              <TabsList className={styles.tabs}>
                {TABS.map((t) => (
                  <TabsTrigger key={t} value={t}>
                    {trans(`wall.tabs.${t}`)}
                    {t !== "FOLLOWING" ? (
                      <span className={styles.tabCount}>
                        {t === "ALL" ? total : (counts[t] ?? 0)}
                      </span>
                    ) : null}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
            {topic ? (
              <Button type="button" size="sm" variant="secondary" onClick={() => setTopic(null)}>
                #{topic} ×
              </Button>
            ) : null}
          </div>

          {me ? (
            <Card className={common.cardCompact}>
              <CardContent className={styles.composer}>
                <span
                  className={mergeClassProp(styles.avatar, isBrand && styles.avatarBrand)}
                  aria-hidden
                >
                  {initials(me.name)}
                </span>
                <div className={common.stackSmall}>
                  <button
                    type="button"
                    className={styles.composerInput}
                    onClick={() => setDialogKind(isBrand ? "OPEN_CALL" : "IDEA")}
                  >
                    {trans(isBrand ? "wall.composerBrand" : "wall.composer")}
                  </button>
                  <span className={common.rowWrap}>
                    {(isBrand
                      ? (["OPEN_CALL", "IDEA", "RESULT", "QUESTION"] as const)
                      : (["IDEA", "RESULT", "QUESTION"] as const)
                    ).map((k) => {
                      const Icon = KIND_ICON[k];
                      return (
                        <Button
                          key={k}
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => setDialogKind(k)}
                        >
                          <Icon data-icon="inline-start" />
                          {trans(`wall.kinds.${k}`)}
                        </Button>
                      );
                    })}
                  </span>
                </div>
              </CardContent>
            </Card>
          ) : (
            <p className={common.hint}>{trans("wall.noProfile")}</p>
          )}

          {items.length ? (
            items.map((p) => (
              <PostCard
                key={p.id}
                post={p}
                busy={act.isLoading}
                onReact={(post, on) => void act.execute("react", post, on)}
                onFollow={(post, on) => void act.execute("follow", post, on)}
                onRemove={(post) => void act.execute("remove", post)}
              />
            ))
          ) : (
            <Card className={common.cardRoomy}>
              <CardContent className={styles.empty}>
                <p className={common.mutedText}>
                  {trans(following ? "wall.emptyFollowing" : "wall.empty")}
                </p>
              </CardContent>
            </Card>
          )}
          {cursor ? (
            <Button
              type="button"
              variant="outline"
              disabled={feed.isLoading}
              onClick={() => void feed.execute(cursor)}
            >
              {feed.isLoading ? <Spinner data-icon="inline-start" /> : null}
              {trans("wall.more")}
            </Button>
          ) : null}
        </div>

        <aside className={common.stack}>
          {isBrand && myOpenCall ? <AtAGlance post={myOpenCall} /> : null}
          {isBrand ? <GoodOpenCalls /> : null}
          <HowItWorks />
          {!isBrand && sidebar.data ? (
            <>
              <PeopleCard
                title={trans("wall.side.followingTitle")}
                subtitle={trans("wall.side.followingCount", { n: sidebar.data.following.length })}
                people={sidebar.data.following}
                note={trans("wall.side.followingNote")}
                empty={trans("wall.side.followingEmpty")}
                busy={followCard.isLoading}
                onToggle={(card) => void followCard.execute(card)}
              />
              <Card className={common.cardRoomy}>
                <CardHeader>
                  <CardTitle className={common.cardTitleWithIcon}>
                    <Hash className={common.iconMuted} aria-hidden />
                    {trans("wall.side.trendingTitle")}
                  </CardTitle>
                  <CardDescription>{trans("wall.side.trendingBody")}</CardDescription>
                </CardHeader>
                <CardContent className={styles.topics}>
                  {sidebar.data.trending.length ? (
                    sidebar.data.trending.map((t) => (
                      <button
                        key={t.topic}
                        type="button"
                        className={styles.topicRow}
                        onClick={() => setTopic(t.topic)}
                      >
                        <strong>#{t.topic}</strong>
                        <span className={common.hint}>
                          {trans("wall.side.postsThisWeek", { n: t.posts })}
                        </span>
                      </button>
                    ))
                  ) : (
                    <p className={common.hint}>{trans("wall.side.noTopics")}</p>
                  )}
                </CardContent>
              </Card>
              <PeopleCard
                title={trans("wall.side.suggestTitle")}
                people={sidebar.data.suggestions}
                note={trans("wall.side.suggestNote")}
                empty={trans("wall.side.suggestEmpty")}
                busy={followCard.isLoading}
                onToggle={(card) => void followCard.execute(card)}
              />
            </>
          ) : null}
        </aside>
      </div>

      {me && dialogKind ? (
        <NewPostDialog
          open
          onOpenChange={(open) => !open && setDialogKind(null)}
          me={me}
          initialKind={dialogKind}
          onCreated={(post) => setItems((prev) => [post, ...prev])}
        />
      ) : null}
    </section>
  );
}

function HowItWorks() {
  const rows = [
    { key: "match", icon: Scale },
    { key: "proposal", icon: FileText },
    { key: "audience", icon: Eye },
    { key: "private", icon: ShieldCheck },
  ] as const;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Info className={common.iconMuted} aria-hidden />
          {trans("wall.how.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className={styles.howRows}>
        {rows.map(({ key, icon: Icon }) => (
          <div key={key} className={styles.howRow}>
            <Icon className={mergeClassProp(common.iconSmall, styles.howIcon)} aria-hidden />
            <span className={common.textColumn}>
              <strong>{trans(`wall.how.${key}.title`)}</strong>
              <span className={common.hint}>{trans(`wall.how.${key}.body`)}</span>
            </span>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function GoodOpenCalls() {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <Lightbulb className={common.iconMuted} aria-hidden />
          {trans("wall.good.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className={styles.howRows}>
        {(["answer", "fees", "close"] as const).map((k) => (
          <p key={k} className={mergeClassProp(common.row, common.hint)}>
            <Check className={mergeClassProp(common.iconSmall, styles.howIcon)} aria-hidden />
            {trans(`wall.good.${k}`)}
          </p>
        ))}
      </CardContent>
    </Card>
  );
}

// F04 · "At a glance" for the brand's newest open call.
function AtAGlance({ post }: { post: WallPost }) {
  const responses = useApi((signal) => wallService.responses(signal, post.id), { immediate: true });
  const r = responses.data;
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          <BarChart3 className={common.iconMuted} aria-hidden />
          {trans("wall.glance.title")}
        </CardTitle>
        <CardDescription>{post.linked_campaign?.title}</CardDescription>
      </CardHeader>
      <CardContent className={common.stackSmall}>
        {r ? (
          <dl className={styles.glance}>
            <div className={common.rowBetween}>
              <dt className={common.mutedText}>{trans("wall.glance.applied")}</dt>
              <dd className={common.numeric}>{r.applied}</dd>
            </div>
            <div className={common.rowBetween}>
              <dt className={common.mutedText}>{trans("wall.glance.strong")}</dt>
              <dd className={mergeClassProp(common.numeric, styles.good)}>{r.strong}</dd>
            </div>
            <div className={common.rowBetween}>
              <dt className={common.mutedText}>{trans("wall.glance.commented")}</dt>
              <dd className={common.numeric}>{r.commented_only}</dd>
            </div>
            <div className={common.rowBetween}>
              <dt className={common.mutedText}>{trans("wall.glance.reactions")}</dt>
              <dd className={common.numeric}>{post.reaction_count}</dd>
            </div>
          </dl>
        ) : (
          <Spinner />
        )}
        <Link to={paths.dashboard.wallPost(post.id)} className={common.link}>
          {trans("wall.seeResponses")}
        </Link>
      </CardContent>
    </Card>
  );
}

function PeopleCard({
  title,
  subtitle,
  people,
  note,
  empty,
  busy,
  onToggle,
}: {
  title: string;
  subtitle?: string;
  people: ProfileCard[];
  note: string;
  empty: string;
  busy: boolean;
  onToggle: (card: ProfileCard) => void;
}) {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <CardTitle className={common.cardTitle}>{title}</CardTitle>
        {subtitle ? <CardDescription>{subtitle}</CardDescription> : null}
      </CardHeader>
      <CardContent className={common.stackSmall}>
        {people.length ? (
          people.map((p) => (
            <div key={p.profile_id} className={styles.person}>
              <span
                className={mergeClassProp(
                  styles.avatarSmall,
                  p.role === "BRAND" && styles.avatarBrand,
                )}
                aria-hidden
              >
                {initials(p.name)}
              </span>
              <span className={common.textColumn}>
                <strong>{p.name}</strong>
                <span className={common.hint}>
                  {[trans(`proposals.side.${p.role}`), p.subtitle].filter(Boolean).join(" · ")}
                </span>
              </span>
              <Button
                type="button"
                size="sm"
                variant={p.following ? "secondary" : "outline"}
                disabled={busy}
                onClick={() => onToggle(p)}
              >
                {p.following ? (
                  <Check data-icon="inline-start" />
                ) : (
                  <UserPlus data-icon="inline-start" />
                )}
                {p.following ? trans("wall.following") : trans("wall.follow")}
              </Button>
            </div>
          ))
        ) : (
          <p className={common.hint}>{empty}</p>
        )}
        <p className={common.hint}>{note}</p>
      </CardContent>
    </Card>
  );
}

export { WallPage as Component };
