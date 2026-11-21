import { BookOpen } from "lucide-react";
import { useEffect } from "react";
import { Link, Navigate } from "react-router-dom";

import { paths } from "@/app/paths";
import { ErrorScreen } from "@/components/ErrorScreen";
import { MenuLanding } from "@/components/MenuLanding";
import { PageLoader } from "@/components/PageLoader";
import { buttonVariants } from "@/components/ui/button";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { proposalService } from "@/services/Proposals/proposalService";
import { recommendationService } from "@/services/Recommendations/recommendationService";

/** How many brands to look at for uploaded documents before settling on the first one. */
const PROBE = 8;

// "Knowledge" in the creator menu. B15 asks one brand's documents, so this opens a brand the
// creator can ask: first a brand with documents ready (brands I'm already dealing with, then
// the best campaigns in my feed), otherwise the brand of the best campaign (its page says
// nothing is uploaded yet and the picker switches brand). With no brand at all it says why.
export function KnowledgeIndexPage() {
  const feed = useApi((signal) => recommendationService.opportunities(signal), {
    immediate: true,
  });
  const proposals = useApi((signal) => proposalService.list(signal, "all"), { immediate: true });
  // The first of the given campaigns whose brand has a readable document, else the first one.
  const pick = useApi(async (signal, campaignIds: string[]) => {
    const views = await Promise.all(
      campaignIds.map((id) => recommendationService.brandView(signal, id).catch(() => null)),
    );
    const ready = views.findIndex((view) =>
      view?.data.documents.some((d) => d.ingest_status === "READY"),
    );
    const base = views.find((view) => view !== null);
    if (!base) throw new Error(trans("knowledgeLanding.emptyTitle"));
    return { ...base, data: campaignIds[ready >= 0 ? ready : views.indexOf(base)] };
  });

  // No published profile yet (404 / 409): nobody to ask, which is the landing, not an error.
  const status = feed.errorResponse?.status;
  const locked = status === 404 || status === 409;
  const ready =
    (Boolean(feed.data) || locked) &&
    (proposals.response !== undefined || Boolean(proposals.error));
  const candidates = ready
    ? [
        ...new Set([
          ...(proposals.data?.items ?? [])
            .filter((p) => p.my_side === "CREATOR")
            .map((p) => p.campaign.id),
          ...(feed.data?.items ?? []).map((i) => i.campaign.id),
        ]),
      ].slice(0, PROBE)
    : [];
  const key = candidates.join(",");
  const runPick = pick.execute;
  useEffect(() => {
    if (key) void runPick(key.split(","));
  }, [key, runPick]);

  if (feed.error && !locked)
    return <ErrorScreen error={feed.error} onRetry={() => void feed.execute()} />;
  if (!ready) return <PageLoader />;

  if (candidates.length) {
    if (pick.data) return <Navigate to={paths.dashboard.opportunityKnowledge(pick.data)} replace />;
    if (!pick.error) return <PageLoader />;
  }

  return (
    <MenuLanding
      title={trans("knowledgeLanding.title")}
      description={trans("knowledgeLanding.description")}
      icon={BookOpen}
      emptyTitle={trans("knowledgeLanding.emptyTitle")}
      emptyText={trans("knowledgeLanding.emptyText")}
    >
      <Link to={paths.dashboard.opportunities} className={buttonVariants()}>
        {trans("knowledgeLanding.opportunities")}
      </Link>
    </MenuLanding>
  );
}

export { KnowledgeIndexPage as Component };
