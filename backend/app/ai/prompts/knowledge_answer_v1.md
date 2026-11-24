# knowledge_answer_v1

Purpose: Answer questions from uploaded brand documents, with sources, or refuse.

The prompt, the output schema (`AnswerOutput`) and the excerpt format live in
`knowledge_answer_v1.py` (`PROMPT_VERSION = "knowledge_answer_v1"`). Grounding is checked
again in code: `app/ai/rag/grounding.py`.
