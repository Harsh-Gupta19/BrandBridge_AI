import axios, {
  AxiosError,
  type AxiosAdapter,
  type AxiosInstance,
  type AxiosResponse,
  type InternalAxiosRequestConfig,
} from "axios";
import { getResponse } from "msw";

import { handlers } from "./handlers";

/**
 * Answers mocked API calls inside the page, before they reach the network.
 *
 * The mocks used to run in a service worker, but a browser can quietly stop routing requests
 * through it (a hard refresh, privacy settings, the tab coming back from Google sign-in), and then
 * every mocked call reached the real backend. Running the same MSW handlers in the axios adapter
 * has no such gap. Calls no handler answers (auth, health, social connect in `brands` mode) go
 * to the backend as usual.
 */
export function installApiMocks(api: AxiosInstance) {
  const network = axios.getAdapter(api.defaults.adapter);

  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    const method = (config.method ?? "get").toUpperCase();
    const request = new Request(api.getUri(config), {
      method,
      headers: Object.entries(config.headers.toJSON()).flatMap(([name, value]) =>
        value == null ? [] : [[name, String(value)] as [string, string]],
      ),
      body: method === "GET" || method === "HEAD" ? undefined : (config.data as BodyInit | null),
    });

    const mocked = await getResponse(handlers, request);
    // No handler, or a handler that passed it on (msw `passthrough()`): use the network.
    if (!mocked || mocked.headers.get("x-msw-intention") === "passthrough") {
      return network(config);
    }

    const text = await mocked.text();
    let data: unknown = text;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      // Not JSON: keep the text.
    }
    const response: AxiosResponse = {
      data,
      status: mocked.status,
      statusText: mocked.statusText,
      headers: Object.fromEntries(mocked.headers.entries()),
      config,
      request: {},
    };
    if (config.validateStatus && !config.validateStatus(response.status)) {
      throw new AxiosError(
        `Request failed with status code ${response.status}`,
        response.status >= 500 ? AxiosError.ERR_BAD_RESPONSE : AxiosError.ERR_BAD_REQUEST,
        config,
        response.request,
        response,
      );
    }
    return response;
  };

  api.defaults.adapter = adapter;
}
