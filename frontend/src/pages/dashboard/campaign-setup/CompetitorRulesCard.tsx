import { Flag, Plus, Search, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ACTIONS, ASSOCIATIONS, LOOKBACK_OPTIONS } from "@/features/campaigns/campaignFlow";
import type { CompetitorRule } from "@/features/campaigns/competitorRules";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { campaignService } from "@/services/Campaigns/campaignService";
import {
  CompetitorAction,
  CompetitorAssociation,
  type CompetitorEntry,
} from "@/services/Campaigns/types";
import common from "@/common.module.scss";

import styles from "./CompetitorRulesCard.module.scss";

// "Who counts as a competitor" (D08): the competitor_registry search and one rule per competitor —
// what counts, how far back, and whether to leave the creator out or flag them.
export function CompetitorRulesCard({
  rules,
  onChange,
}: {
  rules: CompetitorRule[];
  onChange: (rules: CompetitorRule[]) => void;
}) {
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);

  const search = useApi((signal, q: string) => campaignService.searchCompetitors(signal, q));
  const runSearch = search.execute;
  useEffect(() => {
    if (!searching) return;
    const timer = window.setTimeout(() => void runSearch(query), 250);
    return () => window.clearTimeout(timer);
  }, [query, searching, runSearch]);

  const suggestions = (search.data ?? []).filter(
    (entry) => !rules.some((rule) => rule.competitor_id === entry.id),
  );
  const update = (id: string, patch: Partial<CompetitorRule>) =>
    onChange(rules.map((rule) => (rule.competitor_id === id ? { ...rule, ...patch } : rule)));
  const addRule = (entry: CompetitorEntry) => {
    onChange([
      ...rules,
      {
        competitor_id: entry.id,
        competitor: entry,
        association_type: CompetitorAssociation.PaidPartnership,
        lookback_days: 180,
        action: CompetitorAction.Flag,
      },
    ]);
    setQuery("");
    setSearching(false);
  };

  return (
    <Card className={common.cardRoomy}>
      <CardHeader className={styles.header}>
        <div className={common.stackTight}>
          <CardTitle className={common.cardTitle}>{trans("campaign.competitorRules.title")}</CardTitle>
          <CardDescription>{trans("campaign.competitorRules.description")}</CardDescription>
        </div>
        {!searching ? (
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setSearching(true);
              void runSearch("");
            }}
          >
            <Plus data-icon="inline-start" />
            {trans("campaign.competitorRules.add")}
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className={common.stack}>
        {searching ? (
          <div className={styles.search}>
            <InputGroup>
              <InputGroupAddon>
                <Search aria-hidden />
              </InputGroupAddon>
              <InputGroupInput
                autoFocus
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => event.key === "Escape" && setSearching(false)}
                placeholder={trans("campaign.competitorRules.searchPlaceholder")}
                aria-label={trans("campaign.competitorRules.searchPlaceholder")}
              />
            </InputGroup>
            {search.isLoading ? (
              <Spinner />
            ) : suggestions.length ? (
              <ul className={styles.suggestions}>
                {suggestions.map((entry) => (
                  <li key={entry.id}>
                    <button type="button" className={styles.suggestion} onClick={() => addRule(entry)}>
                      <span className={styles.name}>{entry.brand}</span>
                      <span className={common.hint}>{entry.parent_entity}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : query ? (
              <Alert className={common.calloutMuted}>
                <AlertDescription>{trans("campaign.competitorRules.noMatch", { name: query })}</AlertDescription>
              </Alert>
            ) : null}
          </div>
        ) : null}

        {rules.length ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{trans("campaign.competitorRules.competitor")}</TableHead>
                <TableHead>{trans("campaign.competitorRules.association")}</TableHead>
                <TableHead>{trans("campaign.competitorRules.lookback")}</TableHead>
                <TableHead>{trans("campaign.competitorRules.action")}</TableHead>
                <TableHead className={common.srOnly}>{trans("campaign.competitorRules.remove", { name: "" })}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rules.map((rule) => (
                <TableRow key={rule.competitor_id}>
                  <TableCell>
                    <span className={common.textColumn}>
                      <span className={styles.name}>{rule.competitor.brand}</span>
                      <span className={common.hint}>{rule.competitor.parent_entity}</span>
                    </span>
                  </TableCell>
                  <TableCell>
                    <Select
                      value={rule.association_type}
                      onValueChange={(value) =>
                        update(rule.competitor_id, { association_type: value as CompetitorAssociation })
                      }
                    >
                      <SelectTrigger size="sm" aria-label={trans("campaign.competitorRules.association")}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {ASSOCIATIONS.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {trans(option.labelKey)}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Select
                      value={String(rule.lookback_days)}
                      onValueChange={(value) => update(rule.competitor_id, { lookback_days: Number(value) })}
                    >
                      <SelectTrigger size="sm" aria-label={trans("campaign.competitorRules.lookback")}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {LOOKBACK_OPTIONS.map((days) => (
                          <SelectItem key={days} value={String(days)}>
                            {trans("campaign.competitorRules.lookbackDays", { days })}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell>
                    <Select
                      value={rule.action}
                      onValueChange={(value) => update(rule.competitor_id, { action: value as CompetitorAction })}
                    >
                      <SelectTrigger size="sm" aria-label={trans("campaign.competitorRules.action")}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {ACTIONS.map((option) => (
                          <SelectItem key={option.value} value={option.value}>
                            {trans(option.labelKey)}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </TableCell>
                  <TableCell className={styles.removeCell}>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      aria-label={trans("campaign.competitorRules.remove", { name: rule.competitor.brand })}
                      onClick={() => onChange(rules.filter((r) => r.competitor_id !== rule.competitor_id))}
                    >
                      <Trash2 />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : (
          <p className={common.mutedText}>{trans("campaign.competitorRules.empty")}</p>
        )}
        <Alert className={common.calloutMuted}>
          <Flag aria-hidden />
          <AlertDescription>{trans("campaign.competitorRules.flagNote")}</AlertDescription>
        </Alert>
      </CardContent>
    </Card>
  );
}
