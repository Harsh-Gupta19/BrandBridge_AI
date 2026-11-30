import { useState } from "react";
import { toast } from "sonner";

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import { type Campaign, CampaignStatus, CampaignStep } from "@/services/Campaigns/types";

import { pathForCampaignStep } from "./campaignFlow";
import { DRAFT_STATUSES, LIVE_STATUSES } from "./campaignDisplay";

type Confirm = "close" | "archive" | null;

/** What a brand may do with a campaign in its current state (D06 row menu, campaign page). */
export function campaignAbilities(status: CampaignStatus) {
  return {
    duplicate: true,
    close: LIVE_STATUSES.includes(status),
    archive: status === CampaignStatus.Closed || DRAFT_STATUSES.includes(status),
  };
}

/**
 * Duplicate, Close and Archive for one campaign: the calls, the confirmation for the two that
 * change what creators see, and the messages. `onChanged` runs after Close or Archive (reload);
 * Duplicate opens the copy on D08 (or D07 for a draft that was never read).
 */
export function useCampaignActions(campaign: { id: string; title: string } | null, onChanged?: (c: Campaign) => void) {
  const { navigateTo } = useAppNavigate();
  const [confirm, setConfirm] = useState<Confirm>(null);

  const duplicate = useApi(campaignService.duplicate, {
    onSuccess: (copy) => {
      toast.success(trans("campaign.actions.duplicated", { title: copy.title }));
      navigateTo(
        copy.step === CampaignStep.CheckBrief
          ? pathForCampaignStep(CampaignStep.CheckBrief, copy.id)
          : pathForCampaignStep(CampaignStep.Describe, copy.id),
      );
    },
    onError: (error) => toast.error(error.message),
  });
  const close = useApi(campaignService.close, {
    onSuccess: (updated) => {
      setConfirm(null);
      toast.success(trans("campaign.actions.closed", { title: updated.title }));
      onChanged?.(updated);
    },
    onError: (error) => toast.error(error.message),
  });
  const archive = useApi(campaignService.archive, {
    onSuccess: (updated) => {
      setConfirm(null);
      toast.success(trans("campaign.actions.archived", { title: updated.title }));
      onChanged?.(updated);
    },
    onError: (error) => toast.error(error.message),
  });

  const busy = duplicate.isLoading || close.isLoading || archive.isLoading;

  const dialog = campaign ? (
    <AlertDialog open={confirm !== null} onOpenChange={(open) => !open && setConfirm(null)}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {trans(confirm === "archive" ? "campaign.actions.archiveTitle" : "campaign.actions.closeTitle", {
              title: campaign.title,
            })}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {trans(confirm === "archive" ? "campaign.actions.archiveBody" : "campaign.actions.closeBody")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>{trans("campaign.actions.keep")}</AlertDialogCancel>
          <Button
            type="button"
            variant={confirm === "close" ? "destructive" : "default"}
            disabled={busy}
            onClick={() => void (confirm === "archive" ? archive.execute(campaign.id) : close.execute(campaign.id))}
          >
            {trans(confirm === "archive" ? "campaign.actions.archiveConfirm" : "campaign.actions.closeConfirm")}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  ) : null;

  return {
    busy,
    duplicate: () => campaign && void duplicate.execute(campaign.id),
    askClose: () => setConfirm("close"),
    askArchive: () => setConfirm("archive"),
    dialog,
  };
}
