import { act, renderHook, waitFor } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { describe, expect, it, vi } from "vitest";

import { useApi } from "@/hooks/useApi";

function ok<T>(data: T) {
  return Promise.resolve({ data, status: 200 } as AxiosResponse<T>);
}

describe("useApi", () => {
  it("runs immediately and exposes data", async () => {
    const { result } = renderHook(() => useApi(() => ok({ name: "Nike" }), { immediate: true }));

    expect(result.current.isLoading).toBe(true);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.data).toEqual({ name: "Nike" });
    expect(result.current.response?.status).toBe(200);
  });

  it("passes arguments through execute and calls onSuccess", async () => {
    const onSuccess = vi.fn();
    const { result } = renderHook(() => useApi((_signal, id: string) => ok({ id }), { onSuccess }));

    let returned: { id: string } | undefined;
    await act(async () => {
      returned = await result.current.execute("42");
    });

    expect(returned).toEqual({ id: "42" });
    expect(onSuccess).toHaveBeenCalledWith({ id: "42" }, expect.objectContaining({ status: 200 }));
  });

  it("normalizes errors and calls onError", async () => {
    const onError = vi.fn();
    const { result } = renderHook(() =>
      useApi(() => Promise.reject(new AxiosError("Network Error", "ERR_NETWORK")), { onError }),
    );

    await act(async () => {
      await result.current.execute();
    });

    expect(result.current.error?.kind).toBe("network");
    expect(result.current.isLoading).toBe(false);
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({ kind: "network" }));
  });

  it("aborts the in-flight request on unmount", async () => {
    let signal: AbortSignal | undefined;
    const { unmount } = renderHook(() =>
      useApi(
        (s) => {
          signal = s;
          return new Promise<AxiosResponse<never>>(() => {});
        },
        { immediate: true },
      ),
    );

    unmount();
    expect(signal?.aborted).toBe(true);
  });
});
