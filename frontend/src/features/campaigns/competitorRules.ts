import type { Campaign, CompetitorEntry, CompetitorPolicyWrite } from "@/services/Campaigns/types";

/** One competitor rule as edited on D08: the write, plus the registry entry to show. */
export type CompetitorRule = CompetitorPolicyWrite & { competitor: CompetitorEntry };

/** The campaign's saved rules (or those read from the brief) as editable rules. */
export function rulesFrom(campaign: Campaign | null): CompetitorRule[] {
  return (campaign?.competitor_policies ?? []).map((policy) => ({
    competitor_id: policy.competitor.id,
    competitor: policy.competitor,
    association_type: policy.association_type,
    lookback_days: policy.lookback_days,
    action: policy.action,
  }));
}

/** What PUT /campaigns/{id} takes: the rules without the registry entries. */
export function toPolicyWrites(rules: CompetitorRule[]): CompetitorPolicyWrite[] {
  return rules.map(({ competitor: _competitor, ...rule }) => {
    void _competitor;
    return rule;
  });
}
