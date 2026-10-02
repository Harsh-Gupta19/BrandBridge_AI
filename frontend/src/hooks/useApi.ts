import type { AxiosResponse } from "axios";
import { isCancel } from "axios";
import { useCallback, useEffect, useRef, useState } from "react";

import { type AppError, normalizeError } from "@/services/apiError";

// The request receives an AbortSignal so a newer call (or unmount) can cancel it.
export type ApiRequest<TData, TArgs extends unknown[]> = (
  signal: AbortSignal,
  ...args: TArgs
) => Promise<AxiosResponse<TData>>;

export type UseApiOptions<TData> = {
  /** Run once on mount. Only for requests that take no arguments. */
  immediate?: boolean;
  onSuccess?: (data: TData, response: AxiosResponse<TData>) => void;
  onError?: (error: AppError) => void;
};

export type UseApiResult<TData, TArgs extends unknown[]> = {
  data: TData | undefined;
  response: AxiosResponse<TData> | undefined;
  error: AppError | undefined;
  isLoading: boolean;
  /** Resolves with the data, or `undefined` if the call failed or was cancelled. */
  execute: (...args: TArgs) => Promise<TData | undefined>;
  reset: () => void;
};

export function useApi<TData, TArgs extends unknown[] = []>(
  request: ApiRequest<TData, TArgs>,
  options: UseApiOptions<TData> = {},
): UseApiResult<TData, TArgs> {
  const [response, setResponse] = useState<AxiosResponse<TData>>();
  const [error, setError] = useState<AppError>();
  const [isLoading, setIsLoading] = useState(Boolean(options.immediate));

  // Refs keep `execute` stable even when callers pass inline functions.
  const requestRef = useRef(request);
  const optionsRef = useRef(options);
  requestRef.current = request;
  optionsRef.current = options;
  const controllerRef = useRef<AbortController>();

  const execute = useCallback(async (...args: TArgs) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsLoading(true);
    setError(undefined);

    try {
      const result = await requestRef.current(controller.signal, ...args);
      if (controller.signal.aborted) return undefined;
      setResponse(result);
      setIsLoading(false);
      optionsRef.current.onSuccess?.(result.data, result);
      return result.data;
    } catch (caught) {
      if (isCancel(caught) || controller.signal.aborted) return undefined;
      const appError = normalizeError(caught);
      setError(appError);
      setIsLoading(false);
      optionsRef.current.onError?.(appError);
      return undefined;
    }
  }, []);

  const reset = useCallback(() => {
    controllerRef.current?.abort();
    setResponse(undefined);
    setError(undefined);
    setIsLoading(false);
  }, []);

  useEffect(() => {
    if (optionsRef.current.immediate) void execute(...([] as unknown as TArgs));
    return () => controllerRef.current?.abort();
  }, [execute]);

  return { data: response?.data, response, error, isLoading, execute, reset };
}
