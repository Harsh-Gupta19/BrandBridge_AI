import { ArrowLeft, Heart, MessageCircle, Plus, Scale, UserPlus, FileText } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { wallService } from "@/services/Wall/wallService";
import type { WallPost } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";
import { timeAgo } from "@/utils/timeAgo";

import { Breadcrumb } from "../campaigns/discovery/Breadcrumb";
import { PostCard } from "./PostCard";
import styles from "./MyActivityPage.module.scss";

type Tab = "posts" | "comments";

// F05 · My Wall activity: what my posts got, my posts and my comments, and my Wall profile.
export function MyActivityPage() {
  const [tab, setTab] = useState<Tab>("posts");
  const [posts, setPosts] = useState<WallPost[] | null>(null);
  const activity = useApi((signal) => wallService.activity(signal), {
    immediate: true,
    onSuccess: (data) => setPosts(data.posts),
  });
  const act = useApi<unknown, ["react" | "remove", WallPost, boolean?]>(
    async (signal, action, post, on) => {
      if (action === "react") {
        const updated = await wallService.react(signal, post.id, on ?? true);
        setPosts((prev) => (prev ?? []).map((p) => (p.id === post.id ? updated.data : p)));
        return updated;
      }
      const removed = await wallService.remove(signal, post.id);
      setPosts((prev) => (prev ?? []).filter((p) => p.id !== post.id));
      return removed;
    },
  );

  if (activity.error)
    return <ErrorScreen error={activity.error} onRetry={() => void activity.execute()} />;
  if (!activity.data || posts === null) return <PageLoader />;
  const a = activity.data;

  return (
    <section className={styles.root}>
      <header className={styles.header}>
        <div className={common.pageHeader}>
          <Breadcrumb
            items={[
              { label: trans("wall.title"), to: paths.dashboard.wall },
              { label: trans("wall.activity.crumb") },
            ]}
          />
          <h1 className={common.pageTitle}>{trans("wall.activity.title")}</h1>
          <p className={common.pageDescription}>{trans("wall.activity.subtitle")}</p>
        </div>
        <div className={common.rowWrap}>
          <Link to={paths.dashboard.wall} className={buttonVariants({ variant: "ghost" })}>
            <ArrowLeft data-icon="inline-start" />
            {trans("wall.back")}
          </Link>
          <Link to={paths.dashboard.wall} className={buttonVariants()}>
            <Plus data-icon="inline-start" />
            {trans("wall.newPost")}
          </Link>
        </div>
      </header>

      <div className={styles.stats}>
        <Stat
          icon={<FileText className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.posts")}
          value={a.posts_count}
        />
        <Stat
          icon={<Heart className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.reactions")}
          value={a.reactions}
        />
        <Stat
          icon={<MessageCircle className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.comments")}
          value={a.comments_received}
        />
        <Stat
          icon={<UserPlus className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.followers")}
          value={a.followers}
        />
      </div>

      <div className={styles.columns}>
        <div className={common.stack}>
          <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
            <TabsList>
              <TabsTrigger value="posts">
                {trans("wall.activity.tabs.posts")}
                <span className={styles.tabCount}>{posts.length}</span>
              </TabsTrigger>
              <TabsTrigger value="comments">
                {trans("wall.activity.tabs.comments")}
                <span className={styles.tabCount}>{a.comments.length}</span>
              </TabsTrigger>
            </TabsList>
          </Tabs>
          {tab === "posts" ? (
            posts.length ? (
              posts.map((p) => (
                <PostCard
                  key={p.id}
                  post={p}
                  busy={act.isLoading}
                  onReact={(post, on) => void act.execute("react", post, on)}
                  onFollow={() => undefined}
                  onRemove={(post) => void act.execute("remove", post)}
                />
              ))
            ) : (
              <Card className={common.cardRoomy}>
                <CardContent className={styles.empty}>
                  <p className={common.mutedText}>{trans("wall.activity.noPosts")}</p>
                  <Link to={paths.dashboard.wall} className={buttonVariants({ size: "sm" })}>
                    {trans("wall.newPost")}
                  </Link>
                </CardContent>
              </Card>
            )
          ) : a.comments.length ? (
            <ul className={styles.comments}>
              {a.comments.map((cm) => (
                <li key={cm.id}>
                  <Link to={paths.dashboard.wallPost(cm.post_id)} className={styles.comment}>
                    <span className={common.hint}>
                      {trans("wall.activity.on", { post: cm.post_excerpt })}
                    </span>
                    <span className={styles.commentText}>{cm.body}</span>
                    <span className={common.hint}>{timeAgo(cm.created_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className={common.hint}>{trans("wall.activity.noComments")}</p>
          )}
        </div>

        <aside className={common.stack}>
          <Card className={common.cardRoomy}>
            <CardHeader>
              <CardTitle className={common.cardTitle}>
                {trans("wall.activity.profileTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className={styles.profileStats}>
              <MiniStat label={trans("wall.activity.followers")} value={a.followers} />
              <MiniStat label={trans("wall.activity.following")} value={a.following} />
              <MiniStat label={trans("wall.activity.posts")} value={a.posts_count} />
            </CardContent>
          </Card>
          <p className={mergeClassProp(common.hint, styles.note)}>
            <Scale className={common.iconSmall} aria-hidden />
            {trans("wall.activity.neverChanges")}
          </p>
        </aside>
      </div>
    </section>
  );
}

function Stat({ icon, label, value }: { icon: React.ReactNode; label: string; value: number }) {
  return (
    <div className={styles.stat}>
      <span className={mergeClassProp(common.row, common.hint)}>
        {icon}
        {label}
      </span>
      <span className={styles.statValue}>{value.toLocaleString()}</span>
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: number }) {
  return (
    <span className={styles.miniStat}>
      <span className={common.hint}>{label}</span>
      <strong className={common.numeric}>{value}</strong>
    </span>
  );
}

export { MyActivityPage as Component };
