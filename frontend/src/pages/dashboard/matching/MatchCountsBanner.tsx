import { Users } from "lucide-react";
import { useEffect } from "react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { matchingService } from "@/services/Matching/matchingService";
import common from "@/common.module.scss";

import styles from "./MatchCountsBanner.module.scss";

/** After D08 is confirmed (flag on): "Finding creators…", then the stored counts and a link to E01. */
export function MatchCountsBanner({ campaignId }: { campaignId: string }) {
  const page = useApi(matchingService.recommendations);
  const { execute } = page;
  useEffect(() => {
    void execute(campaignId, { limit: 1 });
  }, [execute, campaignId]);
  if (page.error) return null;
  const totals = page.data?.totals;
  return (
    <Alert className={styles.banner}>
      <Users aria-hidden />
      <AlertDescription className={styles.body}>
        {!totals ? (
          <span className={common.row}>
            <Spinner aria-hidden />
            {trans("matching.generating")}
          </span>
        ) : (
          <>
            <span>
              {trans("matching.terms.found", {
                eligible: totals.eligible,
                review: totals.review,
                excluded: totals.excluded,
              })}
            </span>
            <Link className={common.link} to={paths.dashboard.campaignRecommendations(campaignId)}>
              {trans("matching.terms.seeRecommendations")}
            </Link>
          </>
        )}
      </AlertDescription>
    </Alert>
  );
}
