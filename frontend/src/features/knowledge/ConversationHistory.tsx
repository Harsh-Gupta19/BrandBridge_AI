import { MessageSquarePlus, Trash2 } from "lucide-react";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { knowledgeService } from "@/services/Knowledge/knowledgeService";
import type { KnowledgeConversationHistory } from "@/services/Knowledge/types";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { isConversationsEnabled } from "./flags";

import styles from "./ConversationHistory.module.scss";

// Saved Ask conversations (behind VITE_RAG_CONVERSATIONS_ENABLED): "New conversation" and the
// user's saved threads (this campaign's, or the ones not about a campaign), each openable and
// deletable. The parent keeps the open thread's id and shows its messages.

type Props = {
  /** The thread being shown; null for a new one. */
  activeId: string | null;
  /** Show only threads started in this campaign (creator); omit for threads about no campaign. */
  campaignId?: string;
  /** Changes whenever a question was saved, so the list reloads. */
  refreshKey: string | null;
  disabled?: boolean;
  onNew: () => void;
  onOpen: (thread: KnowledgeConversationHistory) => void;
  /** A thread was deleted; the parent starts a new one if it was the open one. */
  onDeleted: (conversationId: string) => void;
};

export function ConversationHistory({ activeId, campaignId, refreshKey, disabled, onNew, onOpen, onDeleted }: Props) {
  const enabled = isConversationsEnabled();
  const list = useApi((signal) => knowledgeService.conversations.list(signal));
  const open = useApi((signal, id: string) => knowledgeService.conversations.history(signal, id));
  const remove = useApi((signal, id: string) => knowledgeService.conversations.remove(signal, id));

  useEffect(() => {
    if (enabled) void list.execute();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, refreshKey]);

  if (!enabled) return null;

  const threads = (list.data?.items ?? []).filter((thread) => (thread.campaign_id ?? undefined) === campaignId);

  const openThread = async (id: string) => {
    const thread = await open.execute(id);
    if (thread) onOpen(thread);
  };

  const deleteThread = async (id: string) => {
    const done = await remove.execute(id).then(() => true, () => false);
    if (remove.error || !done) return;
    onDeleted(id);
    void list.execute();
  };

  return (
    <section className={styles.root} aria-label={trans("knowledge.conversations.title")}>
      <div className={styles.header}>
        <p className={common.eyebrow}>{trans("knowledge.conversations.title")}</p>
        <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={onNew}>
          <MessageSquarePlus aria-hidden />
          {trans("knowledge.conversations.newConversation")}
        </Button>
      </div>

      {list.isLoading && !list.data && (
        <p className={common.hint} role="status">
          <Spinner aria-hidden /> {trans("knowledge.conversations.loading")}
        </p>
      )}
      {list.error && <p className={common.hint} role="alert">{trans("knowledge.conversations.loadError")}</p>}
      {open.error && <p className={common.hint} role="alert">{trans("knowledge.conversations.openError")}</p>}
      {remove.error && <p className={common.hint} role="alert">{trans("knowledge.conversations.deleteError")}</p>}

      {list.data && threads.length === 0 && <p className={common.hint}>{trans("knowledge.conversations.empty")}</p>}
      {threads.length > 0 && (
        <ul className={styles.threads}>
          {threads.map((thread) => (
            <li key={thread.conversation_id} className={styles.thread}>
              <button
                type="button"
                className={mergeClassProp(styles.threadOpen, thread.conversation_id === activeId && styles.threadActive)}
                aria-label={trans("knowledge.conversations.open", { title: thread.title })}
                aria-current={thread.conversation_id === activeId || undefined}
                disabled={disabled || open.isLoading}
                onClick={() => void openThread(thread.conversation_id)}
              >
                <span className={styles.threadTitle}>{thread.title}</span>
                <span className={styles.threadMeta}>
                  {new Date(thread.updated_at).toLocaleDateString()} ·{" "}
                  {thread.message_count === 1
                    ? trans("knowledge.conversations.message")
                    : trans("knowledge.conversations.messages", { count: thread.message_count })}
                </span>
              </button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label={trans("knowledge.conversations.delete", { title: thread.title })}
                disabled={disabled || remove.isLoading}
                onClick={() => void deleteThread(thread.conversation_id)}
              >
                <Trash2 aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      <p className={common.hint}>{trans("knowledge.conversations.keptNote")}</p>
    </section>
  );
}
