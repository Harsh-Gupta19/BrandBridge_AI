import {
  Activity,
  BarChart3,
  Check,
  CircleCheck,
  Eye,
  FileText,
  Hash,
  Info,
  LayoutList,
  Lightbulb,
  Plus,
  Scale,
  ShieldCheck,
  UserPlus,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { wallService } from "@/services/Wall/wallService";
import type { PostKind, ProfileCard, WallPost, WallResponses } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { initials } from "../campaigns/discovery/format";
import { MyOpenCallCard } from "./MyOpenCallCard";
import { NewPostDialog } from "./NewPostDialog";
import { PostCard } from "./PostCard";
import { ResponsesCard } from "./ResponsesCard";
import { WallComposer } from "./WallComposer";
import styles from "./WallPage.module.scss";

// The filter tabs of the mockup. Questions and tips have no tab of their own: they are in All.
type Tab = "ALL" | "OPEN_CALL" | "RESULT" | "IDEA" | "FOLLOWING";
const TABS: Tab[] = ["ALL", "OPEN_CALL", "RESULT", "IDEA", "FOLLOWING"];
type Action = "react" | "follow" | "remove";
interface DialogState {
  kind: PostKind;
  body?: string;
  draft?: WallPost;
}

// F01 · Wall feed (creator) and F04 · Wall (brand). Both have the quick composer, the filter
// tabs and the posts. A creator's side column explains the Wall and lists who they follow,
// topics this week and people to follow. A brand also gets its live open call with who
// responded, and the numbers for it at a glance.
//
// The URL carries what other screens link to: ?tab= opens a filter, ?new=1 opens the full
// composer (F03) and ?draft={id} opens it on one of my drafts.
export function WallPage() {
  const { navigateTo } = useAppNavigate();
  const [params, setParams] = useSearchParams();
  const wanted = params.get("tab");
  const tab: Tab = TABS.includes(wanted as Tab) ? (wanted as Tab) : "ALL";
  const [topic, setTopic] = useState<string | null>(null);
  const [items, setItems] = useState<WallPost[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogState | null>(null);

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

  const me = feed.data?.me ?? null;
  const isBrand = me?.role === "BRAND";
  const myProfileId = me?.profile_id;

  // F04: the brand's newest open call (a live one first) and who responded to it.
  const [myCall, setMyCall] = useState<WallPost | null>(null);
  const [responses, setResponses] = useState<WallResponses>();
  const mine = useApi(
    async (signal) => {
      const activity = await wallService.activity(signal);
      const calls = activity.data.posts.filter(
        (p) =>
          p.kind === "OPEN_CALL" && p.status !== "DRAFT" && p.author.profile_id === myProfileId,
      );
      const call = calls.find((p) => p.status === "PUBLISHED") ?? calls[0] ?? null;
      setMyCall(call);
      setResponses(call ? (await wallService.responses(signal, call.id)).data : undefined);
      return activity;
    },
    { immediate: false },
  );
  const { execute: loadMine } = mine;
  useEffect(() => {
    if (isBrand) void loadMine();
  }, [isBrand, loadMine, myProfileId]);

  // ?new=1 and ?draft={id}: open the full composer, then tidy the URL.
  const draftId = params.get("draft");
  const wantsNew = params.has("new");
  const clearParam = useCallback(
    (name: string) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete(name);
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  const draft = useApi((signal, id: string) => wallService.thread(signal, id), {
    onSuccess: (thread) => {
      if (thread.post.status === "DRAFT" && thread.post.is_mine)
        setDialog({ kind: thread.post.kind, draft: thread.post });
      clearParam("draft");
    },
    onError: () => clearParam("draft"),
  });
  const { execute: loadDraft } = draft;
  useEffect(() => {
    if (!me) return;
    if (draftId) void loadDraft(draftId);
    else if (wantsNew) {
      setDialog({ kind: me.role === "BRAND" ? "OPEN_CALL" : "IDEA" });
      clearParam("new");
    }
  }, [me, draftId, wantsNew, loadDraft, clearParam]);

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
    if (myCall?.id === post.id) void loadMine();
    return removed;
  });
  const followCard = useApi<unknown, [ProfileCard]>(async (signal, card) => {
    const result = await wallService.follow(signal, card.profile_id, card.role, !card.following);
    setItems((prev) =>
      prev.map((p) =>
        p.author.profile_id === card.profile_id
          ? { ...p, following_author: result.data.following }
          : p,
      ),
    );
    void sidebar.execute();
    return result;
  });
  const close = useApi<unknown, [WallPost, boolean]>(async (signal, post, closed) => {
    const updated = await wallService.update(signal, post.id, { closed });
    setMyCall(updated.data);
    replace(updated.data);
    return updated;
  });

  const onCreated = (post: WallPost) => {
    if (post.status === "DRAFT") {
      navigateTo(paths.dashboard.wallMe);
      return;
    }
    // Reload so the post is on top (newest first) and the tab counts are the server's.
    void loadFeed();
    if (post.kind === "OPEN_CALL") void loadMine();
  };

  const counts = useMemo(() => feed.data?.counts ?? {}, [feed.data]);
  const setTab = (next: string) =>
    setParams(next === "ALL" ? {} : { tab: next }, { replace: true });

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
            {isBrand ? (
              <LayoutList data-icon="inline-start" />
            ) : (
              <Activity data-icon="inline-start" />
            )}
            {trans(isBrand ? "wall.myPosts" : "wall.myActivity")}
          </Link>
          {me ? (
            <Button
              type="button"
              onClick={() => setDialog({ kind: isBrand ? "OPEN_CALL" : "IDEA" })}
            >
              <Plus data-icon="inline-start" />
              {trans("wall.newPost")}
            </Button>
          ) : null}
        </div>
      </header>

      <div className={styles.columns}>
        <div className={common.stack}>
          {!isBrand ? (
            <FeedTabs
              tab={tab}
              counts={counts}
              topic={topic}
              onTab={setTab}
              onClearTopic={() => setTopic(null)}
            />
          ) : null}

          {me ? (
            <WallComposer
              me={me}
              onCreated={onCreated}
              onOpenDialog={(k, body) => setDialog({ kind: k, body })}
            />
          ) : (
            <p className={common.hint}>{trans("wall.noProfile")}</p>
          )}

          {isBrand ? (
            <>
              {myCall ? (
                <>
                  <MyOpenCallCard
                    post={myCall}
                    responses={responses}
                    busy={close.isLoading}
                    error={close.error?.message}
                    onClose={(closed) => void close.execute(myCall, closed)}
                  />
                  <ResponsesCard responses={responses} />
                </>
              ) : mine.isLoading ? (
                <Skeleton className={styles.loadingCard} />
              ) : (
                <Card className={common.cardRoomy}>
                  <CardContent className={styles.empty}>
                    <p className={common.mutedText}>{trans("wall.noOpenCall")}</p>
                  </CardContent>
                </Card>
              )}
              <h2 className={styles.sectionTitle}>{trans("wall.feedTitle")}</h2>
              <FeedTabs
                tab={tab}
                counts={counts}
                topic={topic}
                onTab={setTab}
                onClearTopic={() => setTopic(null)}
              />
            </>
          ) : null}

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
                {tab !== "OPEN_CALL" ? (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setTab("OPEN_CALL")}
                  >
                    {trans("wall.emptyAction")}
                  </Button>
                ) : null}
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
          {isBrand && myCall ? <AtAGlance post={myCall} responses={responses} /> : null}
          {isBrand ? <GoodOpenCalls /> : null}
          <HowItWorks brand={isBrand} />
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
                action={
                  sidebar.data.following.length ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      onClick={() => setTab("FOLLOWING")}
                    >
                      {trans("wall.side.seeAll")}
                    </Button>
                  ) : null
                }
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
                          {trans(
                            t.posts === 1 ? "wall.side.postThisWeek" : "wall.side.postsThisWeek",
                            { n: t.posts },
                          )}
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

      {me && dialog ? (
        <NewPostDialog
          open
          onOpenChange={(open) => !open && setDialog(null)}
          me={me}
          initialKind={dialog.kind}
          initialBody={dialog.body}
          draft={dialog.draft}
          onCreated={onCreated}
        />
      ) : null}
    </section>
  );
}

// All · Open calls n · Results n · Ideas n · Following, and the topic picked from Trending.
function FeedTabs({
  tab,
  counts,
  topic,
  onTab,
  onClearTopic,
}: {
  tab: Tab;
  counts: Partial<Record<PostKind, number>>;
  topic: string | null;
  onTab: (tab: string) => void;
  onClearTopic: () => void;
}) {
  return (
    <div className={styles.toolbar}>
      <Tabs value={tab} onValueChange={onTab}>
        <TabsList className={styles.tabs}>
          {TABS.map((t) => (
            <TabsTrigger key={t} value={t}>
              {trans(`wall.tabs.${t}`)}
              {t !== "ALL" && t !== "FOLLOWING" ? (
                <span className={styles.tabCount}>{counts[t] ?? 0}</span>
              ) : null}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>
      {topic ? (
        <Button type="button" size="sm" variant="secondary" onClick={onClearTopic}>
          #{topic}
          <X data-icon="inline-end" aria-label={trans("wall.clearTopic")} />
        </Button>
      ) : (
        <span className={common.hint}>{trans("wall.newestFirst")}</span>
      )}
    </div>
  );
}

function HowItWorks({ brand }: { brand: boolean }) {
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
              <span className={common.hint}>
                {trans(
                  key === "match" && brand ? "wall.how.match.bodyBrand" : `wall.how.${key}.body`,
                )}
              </span>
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
          <div key={k} className={styles.howRow}>
            <CircleCheck className={mergeClassProp(common.iconSmall, styles.howIcon)} aria-hidden />
            <span className={common.mutedText}>{trans(`wall.good.${k}`)}</span>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

// F04 · "At a glance" for the brand's open call: the same numbers as the Responses table.
function AtAGlance({
  post,
  responses: r,
}: {
  post: WallPost;
  responses: WallResponses | undefined;
}) {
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
              <dd className={styles.glanceValue}>{r.applied}</dd>
            </div>
            <div className={common.rowBetween}>
              <dt className={common.mutedText}>{trans("wall.glance.strong")}</dt>
              <dd className={mergeClassProp(styles.glanceValue, styles.good)}>{r.strong}</dd>
            </div>
            <div className={common.rowBetween}>
              <dt className={common.mutedText}>{trans("wall.glance.commented")}</dt>
              <dd className={styles.glanceValue}>{r.commented_only}</dd>
            </div>
          </dl>
        ) : (
          <Skeleton className={styles.loadingGlance} />
        )}
        <p className={common.hint}>{trans("wall.glance.note")}</p>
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
  action,
}: {
  title: string;
  subtitle?: string;
  people: ProfileCard[];
  note: string;
  empty: string;
  busy: boolean;
  onToggle: (card: ProfileCard) => void;
  action?: React.ReactNode;
}) {
  return (
    <Card className={common.cardRoomy}>
      <CardHeader>
        <div className={common.rowBetween}>
          <CardTitle className={common.cardTitle}>{title}</CardTitle>
          {action}
        </div>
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
                variant="outline"
                disabled={busy}
                aria-pressed={p.following}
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
