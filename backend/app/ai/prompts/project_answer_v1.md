# project_answer_v1

Purpose: the public "Ask about this project" assistant. Answers questions about the
BrandBridge AI capstone project from the final project report and the project FAQ, with
citations to report pages, or says what the report does not describe.

The prompt, the output schema (`ProjectAnswerOutput`) and the excerpt format live in
`project_answer_v1.py` (`PROMPT_VERSION = "project_answer_v1"`). Grounding is checked again
in code: `app/ai/rag/grounding.py` (every number must appear in a cited excerpt; every
citation must be an excerpt that was sent).

Differences from `knowledge_answer_v1`:

- Audience: professors, TAs and visitors (no sign-in), not a brand or creator.
- Up to 1000 words, comprehensive where the excerpts allow (the brand assistant
  allows 120), bullets allowed.
- Answers may combine several excerpts; NOT_COVERED only when nothing is relevant, and then
  it suggests a related topic.
- Team-project voice: no individual credit for parts of the work.
