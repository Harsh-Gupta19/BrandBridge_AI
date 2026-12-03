// Public project assistant (no sign-in).
//   GET  /project-assistant/meta -> ProjectMeta
//   POST /project-assistant/ask  -> ProjectAnswer

export type ProjectStatus = "ANSWERED" | "NOT_COVERED" | "OUT_OF_SCOPE";

export interface ProjectCitation {
  title: string;
  section_title: string | null;
  page_from: number | null;
  page_to: number | null;
  source: "report" | "faq";
  snippet: string;
}

export interface ProjectAnswer {
  status: ProjectStatus;
  answer: string;
  fallback: "none" | "extractive" | "canned";
  language: "en" | "hi" | "hinglish";
  citations: ProjectCitation[];
  cache_hit: boolean;
  latency_ms: number;
}

export interface ProjectMeta {
  enabled: boolean;
  title: string;
  intro: string;
  suggestions: string[];
  report_url: string | null;
}
