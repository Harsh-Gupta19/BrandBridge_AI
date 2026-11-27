import {
  ArrowLeft,
  FilePen,
  FileText,
  Heart,
  MessageCircle,
  Pencil,
  Plus,
  Scale,
  Trash2,
  UserPlus,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
import { KIND_ICON } from "./wallFormat";

type Tab = "posts" | "comments";

// F05 · My Wall activity: what my posts got, my drafts and posts, my comments, and my Wall
// profile. A draft is only mine: Continue editing opens it in the composer (F03), Delete asks
// first.
export function MyActivityPage() {
  const [tab, setTab] = useState<Tab>("posts");
  const [posts, setPosts] = useState<WallPost[] | null>(null);
  const [toDelete, setToDelete] = useState<WallPost | null>(null);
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
  const published = posts.filter((p) => p.status !== "DRAFT");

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
          <Link to={paths.dashboard.wallNewPost()} className={buttonVariants()}>
            <Plus data-icon="inline-start" />
            {trans("wall.newPost")}
          </Link>
        </div>
      </header>

      <div className={styles.stats}>
        <Stat
          icon={<FileText className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.posts")}
          value={published.length}
        />
        <Stat
          icon={<Heart className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.reactions")}
          value={a.reactions}
        />
        <Stat
          icon={<UserPlus className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.followers")}
          value={a.followers}
        />
        <Stat
          icon={<MessageCircle className={common.iconMuted} aria-hidden />}
          label={trans("wall.activity.comments")}
          value={a.comments_received}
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
          {act.error ? (
            <Alert variant="destructive">
              <AlertDescription>{act.error.message}</AlertDescription>
            </Alert>
          ) : null}
          {tab === "posts" ? (
            posts.length ? (
              posts.map((p) =>
                p.status === "DRAFT" ? (
                  <DraftCard key={p.id} post={p} busy={act.isLoading} onDelete={setToDelete} />
                ) : (
                  <PostCard
                    key={p.id}
                    post={p}
                    busy={act.isLoading}
                    onReact={(post, on) => void act.execute("react", post, on)}
                    onFollow={() => undefined}
                    onRemove={(post) => void act.execute("remove", post)}
                  />
                ),
              )
            ) : (
              <Card className={common.cardRoomy}>
                <CardContent className={styles.empty}>
                  <p className={common.mutedText}>{trans("wall.activity.noPosts")}</p>
                  <Link
                    to={paths.dashboard.wallNewPost()}
                    className={buttonVariants({ size: "sm" })}
                  >
                    <Plus data-icon="inline-start" />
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
            <Card className={common.cardRoomy}>
              <CardContent className={styles.empty}>
                <p className={common.mutedText}>{trans("wall.activity.noComments")}</p>
              </CardContent>
            </Card>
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
              <MiniStat label={trans("wall.activity.posts")} value={published.length} />
            </CardContent>
          </Card>
          <p className={mergeClassProp(common.hint, styles.note)}>
            <Scale className={common.iconSmall} aria-hidden />
            {trans("wall.activity.neverChanges")}
          </p>
        </aside>
      </div>

      <AlertDialog open={toDelete !== null} onOpenChange={(open) => !open && setToDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{trans("wall.activity.deleteDraft.title")}</AlertDialogTitle>
            <AlertDialogDescription>
              {trans("wall.activity.deleteDraft.body")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{trans("wall.delete.keep")}</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => toDelete && void act.execute("remove", toDelete)}
            >
              {trans("wall.delete.confirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

// A draft: only I see it. Delete, or continue editing in the composer.
function DraftCard({
  post: p,
  busy,
  onDelete,
}: {
  post: WallPost;
  busy: boolean;
  onDelete: (post: WallPost) => void;
}) {
  const Kind = KIND_ICON[p.kind];
  return (
    <article className={styles.draft}>
      <header className={styles.draftHead}>
        <span className={common.rowWrap}>
          <Badge variant="secondary">
            <FilePen data-icon="inline-start" />
            {trans("wall.activity.draft")}
          </Badge>
          <Badge variant="outline">
            <Kind data-icon="inline-start" />
            {trans(`wall.kinds.${p.kind}`)}
          </Badge>
          <span className={common.hint}>
            {trans("wall.activity.draftSaved", { when: timeAgo(p.edited_at ?? p.created_at) })}
          </span>
        </span>
        <span className={common.rowWrap}>
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            className={styles.draftDelete}
            onClick={() => onDelete(p)}
          >
            <Trash2 data-icon="inline-start" />
            {trans("wall.activity.delete")}
          </Button>
          <Link
            to={paths.dashboard.wallNewPost(p.id)}
            className={buttonVariants({ variant: "outline", size: "sm" })}
          >
            <Pencil data-icon="inline-start" />
            {trans("wall.activity.continueEditing")}
          </Link>
        </span>
      </header>
      <p className={styles.draftBody}>{p.body}</p>
    </article>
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
