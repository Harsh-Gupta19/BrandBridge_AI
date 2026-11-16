import { Clock, Languages, Link2, Megaphone, ShieldCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { trans } from "@/i18n";
import type { LinkedCampaign } from "@/services/Wall/types";
import common from "@/common.module.scss";
import { formatCurrency } from "@/utils/formatCurrency";

import { deliverableLabel } from "../proposals/deliverables";
import styles from "./LinkedCampaignCard.module.scss";
import { shortDate } from "./wallFormat";

// The campaign an open call links to: window, pay, deliverables, where, and its rules as chips.
export function LinkedCampaignCard({ campaign: c }: { campaign: LinkedCampaign }) {
  const facts: [string, string][] = [];
  if (c.starts_on || c.ends_on)
    facts.push([
      trans("wall.linked.window"),
      `${shortDate(c.starts_on)} – ${shortDate(c.ends_on)}`,
    ]);
  if (c.max_rate_inr !== null)
    facts.push([
      trans("wall.linked.pay"),
      trans("wall.linked.upTo", { amount: formatCurrency(c.max_rate_inr) }),
    ]);
  if (c.content_types.length)
    facts.push([
      trans("wall.linked.deliverables"),
      c.content_types.map((d) => deliverableLabel(d)).join(" + "),
    ]);
  if (c.geographies.length) facts.push([trans("wall.linked.where"), c.geographies.join(", ")]);
  return (
    <div className={styles.card}>
      <div className={styles.head}>
        <Megaphone className={common.iconMuted} aria-hidden />
        <span className={common.textColumn}>
          <span className={common.row}>
            <strong>{c.title}</strong>
            <Badge variant="outline">
              <Link2 data-icon="inline-start" />
              {trans("wall.linked.badge")}
            </Badge>
          </span>
          <span className={common.hint}>
            {c.brand_name}
            {c.ends_on
              ? ` · ${trans("wall.linked.openUntil", { date: shortDate(c.ends_on) })}`
              : ""}
          </span>
        </span>
      </div>
      {facts.length ? (
        <dl className={styles.facts}>
          {facts.map(([label, value]) => (
            <div key={label} className={styles.fact}>
              <dt className={common.hint}>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {c.languages.length || c.constraints.length || c.exclusivity_days ? (
        <p className={common.rowWrap}>
          {c.languages.length ? (
            <Badge variant="secondary">
              <Languages data-icon="inline-start" />
              {c.languages.join(" or ")}
            </Badge>
          ) : null}
          {c.constraints.map((rule) => (
            <Badge key={rule} className={common.badgeWarning}>
              <ShieldCheck data-icon="inline-start" />
              {rule}
            </Badge>
          ))}
          {c.exclusivity_days ? (
            <Badge variant="outline">
              <Clock data-icon="inline-start" />
              {trans("wall.linked.exclusivity", {
                days: c.exclusivity_days,
                scope: c.exclusivity_scope || trans("proposals.detail.competitors"),
              })}
            </Badge>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}
