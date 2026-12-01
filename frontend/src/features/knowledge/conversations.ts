import type {
  KnowledgeAnswer,
  KnowledgeConversationMessage,
} from "@/services/Knowledge/types";

// Saved Ask conversations (B4): a stored message becomes the same answer object a fresh ask
// returns, so AnswerCard and the chat show it as it was (label and source_kind included).
export function answerOfMessage(message: KnowledgeConversationMessage, conversationId: string): KnowledgeAnswer {
  return {
    status: message.status,
    answer: message.answer,
    route: null,
    target: null,
    fallback: "none",
    language: "en",
    citations: message.citations,
    disclaimer: message.disclaimer,
    conversation_id: conversationId,
    cache_hit: false,
    prompt_version: "",
    latency_ms: 0,
  };
}
