import { ExternalLink } from "lucide-react";

import { PlatformIcon } from "@/components/PlatformIcon";
import { formatCompact, formatDate } from "@/features/creators/setup/format";
import { trans } from "@/i18n";
import type { ContentItem } from "@/services/Creators/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CreatorModelSummary.module.scss";

/** "Your top 3 posts": most views first (likes where the platform shares no views). */
export function TopPosts({ posts }: { posts: ContentItem[] }) {
  return (
    <section className={styles.outputGroup}>
      <h3 className={styles.groupHeading}>{trans("creatorModelSummary.topPosts")}</h3>
      <p className={styles.note}>{trans("creatorModelSummary.topPostsNote")}</p>
      {posts.length ? (
        <ol className={styles.topPosts}>
          {posts.map((post) => (
            <li key={post.id} className={styles.topPost}>
              {post.platform && <PlatformIcon platform={post.platform} size="sm" labelled />}
              <div className={styles.topPostText}>
                <p className={styles.topPostCaption}>
                  {post.caption?.trim() || trans("creatorModelSummary.noCaption")}
                </p>
                <p className={styles.topPostNumbers}>
                  {[
                    post.view_count != null &&
                      trans("creatorModelSummary.views", { count: formatCompact(post.view_count) }),
                    post.like_count != null &&
                      trans("creatorModelSummary.likes", { count: formatCompact(post.like_count) }),
                    post.comment_count != null &&
                      trans("creatorModelSummary.comments", {
                        count: formatCompact(post.comment_count),
                      }),
                    post.published_at && formatDate(post.published_at),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              {post.url && (
                <a
                  href={post.url}
                  target="_blank"
                  rel="noreferrer"
                  className={mergeClassProp(common.link, styles.topPostLink)}
                >
                  <ExternalLink aria-hidden className={common.iconSmall} />
                  {trans("creatorModelSummary.openPost")}
                </a>
              )}
            </li>
          ))}
        </ol>
      ) : (
        <p className={styles.note}>{trans("creatorModelSummary.noTopPosts")}</p>
      )}
    </section>
  );
}
