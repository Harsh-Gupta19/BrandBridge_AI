import { BookOpenText, Lock } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuthStore } from "@/features/auth/authStore";
import { isRagEnabled } from "@/features/knowledge/flags";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { knowledgeCampaignsService } from "@/services/Knowledge/knowledgeCampaignsService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./TheirRulesCard.module.scss";

/**
 * B16 "Their rules". For a creator (RAG on): one askable linked campaign of this brand → B15 for
 * it; several → B15a filtered to the brand; none → locked, no button. Brands viewing the page,
 * or RAG off, keep the locked card.
 */
export function TheirRulesCard({ brandId }: { brandId: string }) {
  const asCreator = useAuthStore((state) => state.activeRole) === "CREATOR";
  const on = isRagEnabled() && asCreator && Boolean(brandId);
  const linked = useApi((signal) => knowledgeCampaignsService.list(signal, brandId), { immediate: on });
  const askable = on
    ? (linked.data?.items ?? []).filter((item) => item.askable && item.documents.ready > 0)
    : [];
  const ready = askable.reduce((total, item) => total + item.documents.ready, 0);
  const target =
    askable.length === 1
      ? paths.dashboard.knowledgeCampaign(askable[0].campaign_id)
      : askable.length > 1
        ? paths.dashboard.knowledgeForBrand(brandId)
        : null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className={common.cardTitleWithIcon}>
          {target ? (
            <BookOpenText aria-hidden className={common.iconMuted} />
          ) : (
            <Lock aria-hidden className={common.iconMuted} />
          )}
          {trans("creatorKnowledge.brandRules.title")}
        </CardTitle>
      </CardHeader>
      <CardContent className={styles.body}>
        {target ? (
          <>
            <p className={styles.text}>
              {ready === 1
                ? trans("creatorKnowledge.brandRules.linkedOne")
                : trans("creatorKnowledge.brandRules.linked", { count: ready })}
            </p>
            <Link to={target} className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), styles.ask)}>
              <BookOpenText aria-hidden />
              {trans("creatorKnowledge.ask")}
            </Link>
          </>
        ) : (
          <>
            <p className={styles.text}>{trans("creatorKnowledge.brandRules.locked")}</p>
            {on && linked.data && <p className={common.hint}>{trans("creatorKnowledge.brandRules.lockedAction")}</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}
