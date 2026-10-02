import { isAxiosError } from "axios";
import { isRouteErrorResponse } from "react-router-dom";

import { trans } from "@/i18n";

export type AppErrorKind =
  | "network"
  | "unauthorized"
  | "forbidden"
  | "not-found"
  | "validation"
  | "server"
  | "chunk-load"
  | "unknown";

export type AppError = {
  kind: AppErrorKind;
  title: string;
  message: string;
  status?: number;
  cause: unknown;
  fieldErrors?: Record<string, string>;
};

type ErrorCopyKey =
  | "network"
  | "unauthorized"
  | "forbidden"
  | "notFound"
  | "validation"
  | "server"
  | "chunkLoad"
  | "unknown";

const copyKeys: Record<AppErrorKind, ErrorCopyKey> = {
  network: "network",
  unauthorized: "unauthorized",
  forbidden: "forbidden",
  "not-found": "notFound",
  validation: "validation",
  server: "server",
  "chunk-load": "chunkLoad",
  unknown: "unknown",
};

function kindFromStatus(status: number): AppErrorKind {
  if (status === 401) return "unauthorized";
  if (status === 403) return "forbidden";
  if (status === 404) return "not-found";
  if (status === 400 || status === 409 || status === 422) return "validation";
  if (status >= 500) return "server";
  return "unknown";
}

// FastAPI returns `{ detail: string }` or `{ detail: [{ msg }] }`.
function messageFromBody(body: unknown): string | undefined {
  if (!body || typeof body !== "object" || !("detail" in body)) return undefined;
  const { detail } = body as { detail: unknown };
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item && typeof item === "object" && "msg" in item ? String(item.msg) : null))
      .filter(Boolean);
    return messages.length ? messages.join(" ") : undefined;
  }
  return undefined;
}

function build(kind: AppErrorKind, cause: unknown, status?: number, message?: string): AppError {
  const copy = copyKeys[kind];
  return {
    kind,
    title: trans(`errors.${copy}.title`),
    message: message ?? trans(`errors.${copy}.message`),
    status,
    cause,
  };
}

// Turns anything thrown (axios, router, lazy import, plain Error) into one shape the UI can render.
export function normalizeError(error: unknown): AppError {
  if (isAxiosError(error)) {
    if (!error.response) return build("network", error);
    const { status, data } = error.response;
    const result = build(kindFromStatus(status), error, status, messageFromBody(data));
    if (Array.isArray(data?.detail)) {
      result.fieldErrors = {};
      for (const item of data.detail) {
        if (Array.isArray(item.loc) && item.loc[0] === "body" && typeof item.loc[1] === "string") {
          result.fieldErrors[item.loc[1]] = String(item.msg);
        }
      }
    }
    return result;
  }

  if (isRouteErrorResponse(error)) {
    return build(kindFromStatus(error.status), error, error.status);
  }

  // A lazy page chunk that no longer exists (usually right after a deploy).
  if (
    error instanceof Error &&
    /dynamically imported module|Importing a module script failed/i.test(error.message)
  ) {
    return build("chunk-load", error);
  }

  if (error instanceof Error && error.message) {
    return build("unknown", error, undefined, error.message);
  }

  return build("unknown", error);
}
