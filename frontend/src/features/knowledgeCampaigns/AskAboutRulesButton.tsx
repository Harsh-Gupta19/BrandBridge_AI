import { BookOpenText } from "lucide-react";
import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { Button, buttonVariants } from "@/components/ui/button";
import { isRagEnabled } from "@/features/knowledge/flags";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { knowledgeCampaignsService } from "@/services/Knowledge/knowledgeCampaignsService";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./AskAboutRulesButton.module.scss";

/**
 * "Ask about their rules" (D4: creators ask on B15 only). Behind VITE_RAG_ENABLED. Opens B15 when
 * the campaign is askable (the creator applied or matched, or it is published, so its product
 * sheet is open to every creator) and it has a ready shared document; otherwise it is shown
 * disabled with the reason (not open · Review only · no documents shared yet).
 */
export function AskAboutRulesButton({ campaignId, className }: { campaignId: string; className?: string }) {
  const campaign = useApi((signal) => knowledgeCampaignsService.get(signal, campaignId), {
    immediate: isRagEnabled() && Boolean(campaignId),
  });
  if (!isRagEnabled() || !campaignId) return null;

  const item = campaign.data;
  // 404: not open for questions (any other error is shown the same way, disabled).
  const notLinked = campaign.error !== undefined;
  const hint = notLinked
    ? trans("creatorKnowledge.askHintNotLinked")
    : item && !item.askable
      ? trans("creatorKnowledge.askHintReview")
      : item && item.documents.ready === 0
        ? trans("creatorKnowledge.askHintNoDocs")
        : null;

  if (item && !hint) {
    return (
      <Link
        to={paths.dashboard.knowledgeCampaign(campaignId)}
        className={mergeClassProp(buttonVariants({ variant: "outline", size: "sm" }), className)}
      >
        <BookOpenText aria-hidden />
        {trans("creatorKnowledge.ask")}
      </Link>
    );
  }
  // Loading, or not available: the same button, disabled, with the reason under it.
  return (
    <span className={mergeClassProp(styles.root, className)}>
      <Button type="button" variant="outline" size="sm" disabled aria-describedby={`ask-hint-${campaignId}`}>
        <BookOpenText aria-hidden />
        {trans("creatorKnowledge.ask")}
      </Button>
      {hint && (
        <span id={`ask-hint-${campaignId}`} className={common.hint}>
          {hint}
        </span>
      )}
    </span>
  );
}
