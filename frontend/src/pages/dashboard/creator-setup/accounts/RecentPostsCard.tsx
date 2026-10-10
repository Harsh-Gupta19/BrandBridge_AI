import { ExternalLink, Eye, Heart, MessageCircle, Repeat2 } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import { ErrorScreen } from "@/components/ErrorScreen";
import { PlatformIcon } from "@/components/PlatformIcon";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from "@/components/ui/item";
import { Skeleton } from "@/components/ui/skeleton";
import { formatCompact, formatDate } from "@/features/creators/setup/format";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import type { ContentItem } from "@/services/Creators/types";

const POSTS_SHOWN = 6;

function Count({ icon: Icon, label, value }: { icon: LucideIcon; label: string; value: number }) {
  return (
    <span className="inline-flex items-center gap-1 tabular-nums" title={label}>
      <Icon className="size-3.5" aria-hidden />
      <span className="sr-only">{label}: </span>
      {formatCompact(value)}
    </span>
  );
}

function PostRow({ item }: { item: ContentItem }) {
  const counts = [
    { icon: Eye, label: trans("creatorSetup.firstSync.posts.views"), value: item.view_count },
    { icon: Heart, label: trans("creatorSetup.firstSync.posts.likes"), value: item.like_count },
    {
      icon: MessageCircle,
      label: trans("creatorSetup.firstSync.posts.comments"),
      value: item.comment_count,
    },
    { icon: Repeat2, label: trans("creatorSetup.firstSync.posts.shares"), value: item.share_count },
  ].filter(
    (count): count is { icon: LucideIcon; label: string; value: number } => count.value != null,
  );

  return (
    <Item variant="outline" size="sm">
      {item.platform ? (
        <ItemMedia>
          <PlatformIcon platform={item.platform} />
        </ItemMedia>
      ) : null}
      <ItemContent className="min-w-0">
        <ItemTitle className="line-clamp-1 w-full">
          {item.caption?.split("\n")[0] || trans("creatorSetup.firstSync.posts.noCaption")}
        </ItemTitle>
        <ItemDescription className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>{formatDate(item.published_at)}</span>
          {item.media_type ? (
            <Badge variant="outline" className="font-normal">
              {trans(`creatorSetup.firstSync.posts.mediaTypes.${item.media_type}`)}
            </Badge>
          ) : null}
          {counts.map((count) => (
            <Count key={count.label} {...count} />
          ))}
        </ItemDescription>
      </ItemContent>
      {item.url ? (
        <ItemActions>
          <a
            href={item.url}
            target="_blank"
            rel="noreferrer"
            className="text-muted-foreground hover:text-foreground"
            aria-label={trans("creatorSetup.firstSync.posts.open")}
          >
            <ExternalLink className="size-4" aria-hidden />
          </a>
        </ItemActions>
      ) : null}
    </Item>
  );
}

// B02 · The newest posts we read, with the likes, comments and views each platform reported.
export function RecentPostsCard({ creatorId }: { creatorId: string }) {
  const posts = useApi(
    (signal) => creatorService.listContent(signal, creatorId, { limit: POSTS_SHOWN }),
    { immediate: true },
  );

  return (
    <Card className="[--card-spacing:--spacing(6)]">
      <CardHeader>
        <CardTitle className="text-lg">{trans("creatorSetup.firstSync.posts.title")}</CardTitle>
        <CardDescription>
          {posts.data
            ? trans("creatorSetup.firstSync.posts.description", { total: posts.data.total })
            : trans("creatorSetup.firstSync.posts.loading")}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {posts.error ? (
          <ErrorScreen error={posts.error} onRetry={() => posts.execute()} />
        ) : !posts.data ? (
          <div className="grid gap-2">
            {Array.from({ length: 3 }, (_, index) => (
              <Skeleton key={index} className="h-14 w-full" />
            ))}
          </div>
        ) : posts.data.items.length ? (
          <ItemGroup className="gap-2">
            {posts.data.items.map((item) => (
              <PostRow key={item.id} item={item} />
            ))}
          </ItemGroup>
        ) : (
          <p className="text-sm text-muted-foreground">
            {trans("creatorSetup.firstSync.posts.empty")}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
