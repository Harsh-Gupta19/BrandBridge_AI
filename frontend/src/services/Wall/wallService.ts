import { api } from "@/services/apiClient";
import type { ProposalDetail } from "@/services/Proposals/types";

import type {
  FollowOut,
  PostCreate,
  PostKind,
  PostUpdate,
  WallActivity,
  WallFeed,
  WallPost,
  WallResponses,
  WallSidebar,
  WallThread,
} from "./types";

// The Wall. Paths are relative to /api/v1; the active role travels in the X-Active-Role header.
export const wallService = {
  feed: (
    signal: AbortSignal,
    params: { kind?: PostKind; topic?: string; following?: boolean; cursor?: string } = {},
  ) => api.get<WallFeed>("/wall", { signal, params: { limit: 20, ...params } }),
  post: (signal: AbortSignal, body: PostCreate) =>
    api.post<WallPost>("/wall/posts", body, { signal }),
  thread: (signal: AbortSignal, id: string) => api.get<WallThread>(`/wall/posts/${id}`, { signal }),
  /** F01 side column: following, topics this week, authors to follow. */
  sidebar: (signal: AbortSignal) => api.get<WallSidebar>("/wall/sidebar", { signal }),
  /** F05: my posts and comments with their numbers. */
  activity: (signal: AbortSignal) => api.get<WallActivity>("/wall/me", { signal }),
  /** F04: who applied via, or commented on, my open call (author only). */
  responses: (signal: AbortSignal, id: string) =>
    api.get<WallResponses>(`/wall/posts/${id}/responses`, { signal }),
  /** Edit or publish my draft; close or reopen my open call. */
  update: (signal: AbortSignal, id: string, body: PostUpdate) =>
    api.patch<WallPost>(`/wall/posts/${id}`, body, { signal }),
  remove: (signal: AbortSignal, id: string) => api.delete<void>(`/wall/posts/${id}`, { signal }),
  comment: (signal: AbortSignal, id: string, body: string) =>
    api.post<WallThread>(`/wall/posts/${id}/comments`, { body }, { signal }),
  react: (signal: AbortSignal, id: string, on: boolean) =>
    on
      ? api.put<WallPost>(`/wall/posts/${id}/reaction`, null, { signal })
      : api.delete<WallPost>(`/wall/posts/${id}/reaction`, { signal }),
  follow: (signal: AbortSignal, profileId: string, kind: "BRAND" | "CREATOR", on: boolean) =>
    on
      ? api.put<FollowOut>(`/wall/follows/${profileId}`, { kind }, { signal })
      : api.delete<FollowOut>(`/wall/follows/${profileId}`, { signal }),
  /** The bridge: an ordinary proposal from a thread (creator pitches, brand invites). */
  toProposal: (
    signal: AbortSignal,
    id: string,
    body: { campaign_id?: string | null; message?: string | null; amount?: number | null },
  ) => api.post<ProposalDetail>(`/wall/posts/${id}/to-proposal`, body, { signal }),
};
