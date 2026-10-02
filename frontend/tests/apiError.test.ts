import { AxiosError, AxiosHeaders, type AxiosResponse } from "axios";
import { describe, expect, it } from "vitest";

import { normalizeError } from "@/services/apiError";

function axiosErrorWith(status: number, data: unknown) {
  const response = {
    status,
    data,
    headers: {},
    config: { headers: new AxiosHeaders() },
    statusText: "",
  };
  return new AxiosError(
    "Request failed",
    "ERR_BAD_RESPONSE",
    undefined,
    undefined,
    response as AxiosResponse,
  );
}

describe("normalizeError", () => {
  it("maps HTTP status codes to error kinds", () => {
    expect(normalizeError(axiosErrorWith(401, {})).kind).toBe("unauthorized");
    expect(normalizeError(axiosErrorWith(403, {})).kind).toBe("forbidden");
    expect(normalizeError(axiosErrorWith(404, {})).kind).toBe("not-found");
    expect(normalizeError(axiosErrorWith(503, {})).kind).toBe("server");
  });

  it("uses the FastAPI detail message when present", () => {
    expect(normalizeError(axiosErrorWith(400, { detail: "Budget too low" })).message).toBe(
      "Budget too low",
    );
    const validation = normalizeError(
      axiosErrorWith(422, { detail: [{ msg: "Field required" }, { msg: "Must be positive" }] }),
    );
    expect(validation.kind).toBe("validation");
    expect(validation.message).toBe("Field required Must be positive");
  });

  it("treats an axios error without a response as a network error", () => {
    expect(normalizeError(new AxiosError("Network Error", "ERR_NETWORK")).kind).toBe("network");
  });

  it("detects failed lazy page imports", () => {
    const error = new TypeError("Failed to fetch dynamically imported module: /assets/HomePage.js");
    expect(normalizeError(error).kind).toBe("chunk-load");
  });

  it("falls back to unknown for anything else", () => {
    expect(normalizeError(new Error("Boom")).message).toBe("Boom");
    expect(normalizeError("weird").kind).toBe("unknown");
  });
});
