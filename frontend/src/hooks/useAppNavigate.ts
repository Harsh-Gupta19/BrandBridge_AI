import { useCallback } from "react";
import { type NavigateOptions, useNavigate } from "react-router-dom";

// One navigation helper for the whole app. Pass a URL from `paths`:
//   const { navigateTo, goBack } = useAppNavigate();
//   navigateTo(paths.dashboard.campaignDetail(id));
//   navigateTo(paths.login, { replace: true });
export function useAppNavigate() {
  const navigate = useNavigate();

  const navigateTo = useCallback(
    (url: string, options?: NavigateOptions) => navigate(url, options),
    [navigate],
  );

  const goBack = useCallback(() => navigate(-1), [navigate]);

  return { navigateTo, goBack };
}
