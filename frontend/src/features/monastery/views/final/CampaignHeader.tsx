import { useState } from "react";

import { words } from "../../data/format";
import type { CampaignHeader as Header, Requirements } from "../../data/tryCampaign";
import { mt } from "../../strings";
import { Button } from "@/components/ui/button";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./CampaignHeader.module.scss";

const rupees = (v: number) => `₹${Math.round(v).toLocaleString("en-IN")}`;

/**
 * The campaign above the three lists, as the judges' full card showed it (P3-A): title, facts, the brief (three lines,
 * expandable) and the "Brand's requirements" box. An edited requirement shows the original struck through, the
 * edited value and an "edited" chip; Reset in the editor restores both.
 */
export function CampaignHeader({
  header,
  category,
  objective,
  original,
  current,
  cardWords,
}: {
  header: Header;
  category: string;
  objective: string;
  original: Requirements;
  current: Requirements;
  cardWords: Record<string, string>;
}) {
  const [open, setOpen] = useState(false);
  // Only a brief longer than the three collapsed lines gets the toggle.
  const long = header.brief.split("\n").length > 3 || header.brief.length > 280;
  // The card writes a missing amount as "₹-": treat it as absent.
  const f: Record<string, string> = Object.fromEntries(
    Object.entries(header.facts).filter(([, v]) => !/^₹?\s*[-–]?$/.test(v.trim())),
  );
  const platforms = [f.platforms, f.content].filter(Boolean).join(" · ");
  const facts: [string, string | undefined][] = [
    [
      mt("tryc.factCategory"),
      [words(category), f.vertical && f.vertical !== category ? words(f.vertical) : null]
        .filter(Boolean)
        .join(" · "),
    ],
    [mt("tryc.factDeclared"), f.categories],
    [
      mt("tryc.factPlatforms"),
      header.deliverables ? `${platforms} — ${header.deliverables}` : platforms,
    ],
    [mt("tryc.factLanguages"), f.languages],
    [
      mt("tryc.factOffer"),
      header.offered === null || header.offered === undefined
        ? mt("tryc.offerNone")
        : mt("tryc.offerNote", { offer: rupees(header.offered) }),
    ],
    [mt("tryc.factRateBudget"), [f["max rate"], f.budget].filter(Boolean).join(" · ")],
    [mt("tryc.factFollowers"), f["min followers"]],
    [
      mt("tryc.factAudience"),
      f["audience age"]
        ? mt("tryc.audience", { age: f["audience age"], gender: f.gender ?? "" })
        : undefined,
    ],
    [mt("tryc.factConstraints"), header.constraints ?? undefined],
  ];
  const say = (values: string[]) =>
    values.map((v) => cardWords[v] ?? words(v)).join(", ") || mt("tryc.notStated");

  return (
    <section className={styles.root} aria-label={header.title}>
      <header className={styles.head}>
        <h3 className={styles.title}>{header.title}</h3>
        <span className={styles.chip}>
          {f.objective ? mt("tryc.headerObjective", { objective, brief: f.objective }) : objective}
        </span>
        <span className={styles.chip}>{words(category)}</span>
      </header>

      <div className={styles.columns}>
        <dl className={styles.facts}>
          {facts
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <div key={k} className={styles.fact}>
                <dt className={styles.factKey}>{k}</dt>
                <dd className={styles.factValue}>{v}</dd>
              </div>
            ))}
        </dl>

        <div className={styles.box}>
          <p className={styles.boxTitle}>{mt("tryc.boxTitle")}</p>
          <ul className={styles.boxList}>
            {header.requirements_box.map((row) => {
              const field = row.field as keyof Requirements | null;
              const changed =
                field !== null &&
                field in current &&
                (current[field].length !== original[field].length ||
                  current[field].some((v, i) => v !== original[field][i]));
              return (
                <li key={row.label} className={styles.boxRow}>
                  <span className={styles.boxLabel}>{row.label}:</span>{" "}
                  {changed && field ? (
                    <>
                      <s className={styles.struck}>{row.text}</s>{" "}
                      <span className={styles.editedValue}>{say(current[field])}</span>{" "}
                      <span className={styles.editedChip}>{mt("tryc.edited")}</span>
                    </>
                  ) : (
                    row.text
                  )}
                </li>
              );
            })}
          </ul>
          <p className={styles.boxNote}>{mt("tryc.boxNote")}</p>
        </div>
      </div>

      <div className={styles.brief}>
        <p className={styles.briefTitle}>{mt("tryc.briefTitle")}</p>
        <p className={mergeClassProp(styles.briefText, long && !open && styles.briefClamped)}>
          {header.brief}
        </p>
        {long && (
          <Button
            variant="link"
            size="sm"
            className={styles.briefToggle}
            onClick={() => setOpen((o) => !o)}
          >
            {mt(open ? "tryc.hideBrief" : "tryc.showBrief")}
          </Button>
        )}
      </div>
    </section>
  );
}
