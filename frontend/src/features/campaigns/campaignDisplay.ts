import { paths } from "@/app/paths";
import common from "@/common.module.scss";
import { trans, type TranslationKey } from "@/i18n";
import { CampaignStatus, CampaignStep, type CampaignSummary } from "@/services/Campaigns/types";

import { pathForCampaignStep } from "./campaignFlow";

// How a campaign row reads on D05 (brand home) and D06 (campaigns): its window, state badge and
// the one action that fits where it stands.

export const DRAFT_STATUSES = [CampaignStatus.Draft, CampaignStatus.Parsed, CampaignStatus.Ready];
export const LIVE_STATUSES = [CampaignStatus.Published, CampaignStatus.Paused];
export const CLOSED_STATUSES = [CampaignStatus.Closed, CampaignStatus.Archived];

const shortDay = (iso: string) => new Date(`${iso}T00:00:00`);

/** "12–26 Oct", "28 Oct – 3 Nov", "ongoing" (a start, no end) or "not set". */
export function campaignWindow(campaign: Pick<CampaignSummary, "starts_on" | "ends_on">) {
  if (!campaign.starts_on) return trans("campaign.list.noWindow");
  if (!campaign.ends_on) return trans("campaign.list.ongoing");
  const start = shortDay(campaign.starts_on);
  const end = shortDay(campaign.ends_on);
  const month = (date: Date) => date.toLocaleDateString("en-GB", { month: "short" });
  return start.getMonth() === end.getMonth()
    ? `${start.getDate()}–${end.getDate()} ${month(end)}`
    : `${start.getDate()} ${month(start)} – ${end.getDate()} ${month(end)}`;
}

export function statusLabel(status: CampaignStatus) {
  return trans(`campaign.status.${status}` as TranslationKey);
}

/** Badge class for a state; undefined means the plain secondary badge. */
export function statusClass(status: CampaignStatus): string | undefined {
  if (status === CampaignStatus.Published) return common.badgeSuccess;
  if (status === CampaignStatus.Parsed || status === CampaignStatus.Ready || status === CampaignStatus.Draft) {
    return common.badgeWarning;
  }
  return undefined;
}

/** The row's button: Continue (draft), Review (brief to check), Open (live → campaign page),
 * Results (closed → E08). */
export function campaignAction(campaign: Pick<CampaignSummary, "id" | "status" | "step">) {
  if (campaign.status === CampaignStatus.Parsed) {
    return { label: trans("campaign.list.reviewAction"), path: pathForCampaignStep(CampaignStep.CheckBrief, campaign.id), quiet: false };
  }
  if (DRAFT_STATUSES.includes(campaign.status)) {
    return { label: trans("campaign.list.continue"), path: pathForCampaignStep(campaign.step, campaign.id), quiet: false };
  }
  if (CLOSED_STATUSES.includes(campaign.status)) {
    // D06: "results for closed ones" (E08).
    return { label: trans("campaign.list.results"), path: paths.dashboard.campaignResults(campaign.id), quiet: true };
  }
  // A live campaign opens on its own page; the ranked creators (E01) are one click from there.
  return { label: trans("campaign.list.open"), path: paths.dashboard.campaignDetail(campaign.id), quiet: false };
}

/** Text a brand imported on D06 ("Import brief"), picked up once by D07. */
const IMPORTED_BRIEF_KEY = "brandbridge.importedBrief";

export function storeImportedBrief(text: string) {
  try {
    sessionStorage.setItem(IMPORTED_BRIEF_KEY, text);
  } catch {
    // Private mode: the brand pastes it instead.
  }
}

export function peekImportedBrief(): string | null {
  try {
    return sessionStorage.getItem(IMPORTED_BRIEF_KEY);
  } catch {
    return null;
  }
}

export function takeImportedBrief(): string | null {
  try {
    const text = sessionStorage.getItem(IMPORTED_BRIEF_KEY);
    sessionStorage.removeItem(IMPORTED_BRIEF_KEY);
    return text;
  } catch {
    return null;
  }
}
