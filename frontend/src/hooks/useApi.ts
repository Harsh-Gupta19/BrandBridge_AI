import { isAxiosError, isCancel, type AxiosResponse } from "axios";
import { useCallback, useEffect, useRef, useState } from "react";

import { type AppError, normalizeError } from "@/services/apiError";

export type ApiRequest<TData, TArgs extends unknown[]> = (
  signal: AbortSignal,
  ...args: TArgs
) => Promise<AxiosResponse<TData>>;

export interface UseApiOptions<TData> {
  /** Run once when the hook mounts. Use only with requests that take no arguments. */
  immediate?: boolean;
  onSuccess?: (data: TData, response: AxiosResponse<TData>) => void;
  onError?: (error: AppError) => void;
}

export interface UseApiResult<TData, TArgs extends unknown[]> {
  /** Response body returned by Axios. */
  data: TData | undefined;
  /** Full successful Axios response, including headers and status. */
  response: AxiosResponse<TData> | undefined;
  /** Normalized error that is safe for the UI to display. */
  error: AppError | undefined;
  /** Original Axios error response, when the server returned one. */
  errorResponse: AxiosResponse<unknown> | undefined;
  isLoading: boolean;
  /** Run the request. Resolves with response data, or undefined on failure/cancellation. */
  execute: (...args: TArgs) => Promise<TData | undefined>;
  /** Cancel an active request and clear the result and errors. */
  reset: () => void;
}

export const useApi = <TData, TArgs extends unknown[] = []>(
  request: ApiRequest<TData, TArgs>,
  options: UseApiOptions<TData> = {},
): UseApiResult<TData, TArgs> => {
  const [response, setResponse] = useState<AxiosResponse<TData>>();
  const [error, setError] = useState<AppError>();
  const [errorResponse, setErrorResponse] = useState<AxiosResponse<unknown>>();
  const [isLoading, setIsLoading] = useState(false);

  // Refs keep execute stable while letting it use the latest request and callbacks.
  const requestRef = useRef(request);
  const optionsRef = useRef(options);
  const controllerRef = useRef<AbortController>();
  requestRef.current = request;
  optionsRef.current = options;

  const execute = useCallback(async (...args: TArgs): Promise<TData | undefined> => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setIsLoading(true);
    setError(undefined);
    setErrorResponse(undefined);

    try {
      const nextResponse = await requestRef.current(controller.signal, ...args);
      if (controller.signal.aborted) return undefined;

      setResponse(nextResponse);
      optionsRef.current.onSuccess?.(nextResponse.data, nextResponse);
      return nextResponse.data;
    } catch (caught) {
      if (isCancel(caught) || controller.signal.aborted) return undefined;

      const nextError = normalizeError(caught);
      setError(nextError);
      if (isAxiosError(caught)) setErrorResponse(caught.response);
      optionsRef.current.onError?.(nextError);
      return undefined;
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = undefined;
        setIsLoading(false);
      }
    }
  }, []);

  const reset = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = undefined;
    setResponse(undefined);
    setError(undefined);
    setErrorResponse(undefined);
    setIsLoading(false);
  }, []);

  useEffect(() => {
    if (optionsRef.current.immediate) void execute(...([] as unknown as TArgs));
    return () => controllerRef.current?.abort();
  }, [execute]);

  return {
    data: response?.data,
    response,
    error,
    errorResponse,
    isLoading,
    execute,
    reset,
  };
};
