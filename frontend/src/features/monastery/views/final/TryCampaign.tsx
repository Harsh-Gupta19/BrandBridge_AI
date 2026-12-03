import { RotateCcw, X } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { StoryLine } from "../../components/StoryLine";
import { f3, words } from "../../data/format";
import {
  COMPONENTS,
  EDITABLE,
  TRY_PACK_COMMAND,
  loadTryPack,
  moves,
  rankHyNp,
  sameRequirements,
  type Components,
  type EditableField,
  type Move,
  type PoolRow,
  type Requirements,
  type Scored,
  type TaxonomyOption,
  type TryCampaign as Campaign,
  type TryPack,
} from "../../data/tryCampaign";
import { mt, type MonasteryKey } from "../../strings";
import { CampaignHeader } from "./CampaignHeader";
import { PageLoader } from "@/components/PageLoader";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

import step from "../matching/StepContent.module.scss";
import styles from "./Final.module.scss";

const TOP = 10;

/** Try a campaign (design brief §5, option B): dev only, from the private pack. */
export function TryCampaign() {
  const [pack, setPack] = useState<TryPack | null | undefined>(undefined);

  useEffect(() => {
    const ctrl = new AbortController();
    loadTryPack(ctrl.signal).then((p) => !ctrl.signal.aborted && setPack(p));
    return () => ctrl.abort();
  }, []);

  return (
    <div className={styles.rootWide}>
      <StoryLine current="final" />
      <header className={styles.header}>
        <h2 className={styles.title}>{mt("tryc.title")}</h2>
        <p className={styles.question}>{mt("tryc.lead")}</p>
      </header>
      {pack === undefined && <PageLoader label={mt("tryc.loading")} />}
      {pack === null && (
        <Alert>
          <AlertTitle>{mt("tryc.devOnlyTitle")}</AlertTitle>
          <AlertDescription>
            <p>{mt("tryc.devOnly")}</p>
            <code className={styles.command}>{TRY_PACK_COMMAND}</code>
            <p>{mt("tryc.devOnlyBuild")}</p>
          </AlertDescription>
        </Alert>
      )}
      {pack && <Workbench pack={pack} />}
    </div>
  );
}

function Workbench({ pack }: { pack: TryPack }) {
  const [key, setKey] = useState(pack.campaigns[0]?.key ?? "");
  const campaign = pack.campaigns.find((c) => c.key === key) ?? pack.campaigns[0];
  if (!campaign) return null;
  return (
    <>
      <div className={styles.picker}>
        <label htmlFor="try-campaign" className={styles.fieldLabel}>
          {mt("tryc.campaign")}
        </label>
        <select
          id="try-campaign"
          className={styles.select}
          value={campaign.key}
          onChange={(e) => setKey(e.target.value)}
        >
          {pack.campaigns.map((c) => (
            <option key={c.key} value={c.key}>
              {mt("tryc.campaignOption", {
                key: c.key,
                category: words(c.category),
                objective: c.objective,
              })}
              {c.in_viewer ? mt("tryc.inViewer") : ""}
            </option>
          ))}
        </select>
        <span className={step.source}>{mt("tryc.privateNote")}</span>
      </div>
      {/* A new campaign starts from its own requirements. */}
      <CampaignView key={campaign.key} pack={pack} campaign={campaign} />
    </>
  );
}

function CampaignView({ pack, campaign }: { pack: TryPack; campaign: Campaign }) {
  const [req, setReq] = useState<Requirements>(campaign.requirements);
  const edited = !sameRequirements(req, campaign.requirements);
  const original = useMemo(() => rankHyNp(pack, campaign, campaign.requirements), [pack, campaign]);
  const live = useMemo(
    () => (edited ? rankHyNp(pack, campaign, req) : original),
    [edited, pack, campaign, req, original],
  );

  const b0 = [...campaign.pool].sort((a, b) => a.b0_rank - b.b0_rank).slice(0, TOP);
  const cf2 = campaign.pool
    .filter((r) => r.cf2_rank !== null)
    .sort((a, b) => (a.cf2_rank as number) - (b.cf2_rank as number))
    .slice(0, TOP);
  const hy = live.slice(0, TOP);
  const tops = {
    B0: new Set(b0.map((r) => r.creator)),
    CF2: new Set(cf2.map((r) => r.creator)),
    "HY-NP": new Set(hy.map((s) => s.row.creator)),
  };
  const others = (creator: string, self: keyof typeof tops) =>
    (Object.keys(tops) as (keyof typeof tops)[]).filter((k) => k !== self && tops[k].has(creator));
  const name = (r: PoolRow) => pack.creators[r.creator]?.name ?? r.creator;
  const captions = (r: PoolRow) => pack.creators[r.creator]?.captions ?? [];

  return (
    <>
      {campaign.header && (
        <CampaignHeader
          header={campaign.header}
          category={campaign.category}
          objective={campaign.objective}
          original={campaign.requirements}
          current={req}
          cardWords={pack.card_words ?? {}}
        />
      )}
      <div className={styles.lists}>
        <List title={mt("tryc.b0Title")}>
          {b0.map((r) => (
            <CreatorItem
              key={r.creator}
              rank={r.b0_rank}
              name={name(r)}
              captions={captions(r)}
              row={r}
              ca={r.ca}
              parts={r.components}
              sb={r.b0_sb}
              sc={r.sc}
              gate={r.gate}
              noPosts={r.no_posts}
              also={others(r.creator, "B0")}
            />
          ))}
        </List>
        <List title={mt("tryc.cf2Title")}>
          {cf2.map((r) => (
            <CreatorItem
              key={r.creator}
              rank={r.cf2_rank as number}
              name={name(r)}
              captions={captions(r)}
              row={r}
              ca={r.ca}
              parts={r.components}
              sb={r.cf2?.sb ?? 0}
              sc={r.cf2?.sc ?? 0}
              gate={r.cf2?.gate ?? false}
              noPosts={r.no_posts}
              also={others(r.creator, "CF2")}
            />
          ))}
        </List>
        <List title={mt(edited ? "tryc.hynpEdited" : "tryc.hynpTitle")}>
          {hy.map((s) => (
            <CreatorItem
              key={s.row.creator}
              rank={s.rank}
              name={s.name}
              captions={captions(s.row)}
              row={s.row}
              ca={s.caUsed}
              parts={s.parts}
              sb={s.sb}
              sc={s.row.sc}
              gate={s.row.gate}
              noPosts={s.noPosts}
              also={others(s.row.creator, "HY-NP")}
            />
          ))}
        </List>
      </div>

      <Editor
        taxonomy={pack.taxonomy}
        req={req}
        edited={edited}
        onChange={setReq}
        onReset={() => setReq(campaign.requirements)}
      />

      <Moved original={original} live={live} edited={edited} />
    </>
  );
}

function List({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className={styles.list}>
      <h3 className={styles.listTitle}>{title}</h3>
      {children}
    </section>
  );
}

/** "4/5": Judge A / Judge B on one question ("–" for a judge who did not rate the pair). */
function judges(r: PoolRow["ratings"], q: "content_fit" | "brand_overall" | "creator_accept") {
  return `${r.A?.[q] ?? "–"}/${r.B?.[q] ?? "–"}`;
}

function CreatorItem(props: {
  rank: number;
  name: string;
  captions: string[];
  row: PoolRow;
  ca: number;
  parts: Components;
  sb: number;
  sc: number;
  gate: boolean;
  noPosts: boolean;
  also: string[];
}) {
  const { row } = props;
  const rated = row.ratings.A || row.ratings.B;
  return (
    <details className={styles.creator}>
      <summary className={styles.creatorSummary}>
        <span className={styles.rank}>{props.rank}</span>
        <span className={styles.creatorMain}>
          <span className={styles.creatorName}>{props.name}</span>
          <span className={styles.marks}>
            {props.also.length > 0 && (
              <span className={styles.mark}>
                {mt("tryc.alsoIn", { lists: props.also.join(", ") })}
              </span>
            )}
            {props.noPosts && <span className={styles.markWarn}>{mt("tryc.noPosts")}</span>}
            {!props.gate && <span className={styles.markWarn}>{mt("tryc.belowGate")}</span>}
          </span>
          <span className={styles.creatorNumbers}>
            {mt("tryc.scores", { ca: f3(props.ca), sb: f3(props.sb), sc: f3(props.sc) })}
          </span>
          <span className={styles.creatorNumbers}>
            {rated
              ? mt("tryc.ratings", {
                  content: judges(row.ratings, "content_fit"),
                  brand: judges(row.ratings, "brand_overall"),
                  accept: judges(row.ratings, "creator_accept"),
                })
              : mt("tryc.notRated")}
          </span>
        </span>
      </summary>
      <div className={styles.creatorDetail}>
        <p className={styles.fieldLabel}>{mt("tryc.breakdown")}</p>
        <div className={styles.components}>
          {COMPONENTS.map((k) => (
            <span key={k}>
              {k} {props.parts[k] === null ? mt("tryc.componentOff") : f3(props.parts[k])}
            </span>
          ))}
        </div>
        {props.captions.length ? (
          <ul className={styles.captions}>
            {props.captions.map((c, i) => (
              <li key={i}>{c}</li>
            ))}
          </ul>
        ) : (
          <p className={step.note}>{mt("tryc.noCaptions")}</p>
        )}
      </div>
    </details>
  );
}

const OPTIONS: Record<EditableField, keyof TryPack["taxonomy"]> = {
  subcategories: "subcategories",
  formats_wanted: "formats",
  intents: "intents",
  subject_tags: "subject_tags",
  commercial_intents: "commercial_intents",
};

function Editor({
  taxonomy,
  req,
  edited,
  onChange,
  onReset,
}: {
  taxonomy: TryPack["taxonomy"];
  req: Requirements;
  edited: boolean;
  onChange: (r: Requirements) => void;
  onReset: () => void;
}) {
  return (
    <section className={step.block}>
      <h3 className={step.blockTitle}>{mt("tryc.editorTitle")}</h3>
      <p className={step.note}>{mt("tryc.editorNote")}</p>
      <div className={styles.fields}>
        {EDITABLE.map((field) => (
          <FieldEditor
            key={field}
            field={field}
            options={taxonomy[OPTIONS[field]]}
            values={req[field]}
            onChange={(values) => onChange({ ...req, [field]: values })}
          />
        ))}
      </div>
      <div className={styles.actions}>
        <Button variant="outline" size="sm" disabled={!edited} onClick={onReset}>
          <RotateCcw aria-hidden />
          {mt("tryc.reset")}
        </Button>
      </div>
    </section>
  );
}

function FieldEditor({
  field,
  options,
  values,
  onChange,
}: {
  field: EditableField;
  options: TaxonomyOption[];
  values: string[];
  onChange: (values: string[]) => void;
}) {
  const label = (id: string) => options.find((o) => o.id === id)?.name ?? words(id);
  const free = options.filter((o) => !values.includes(o.id));
  const groups = new Map<string, TaxonomyOption[]>();
  for (const o of free) groups.set(o.parent ?? "", [...(groups.get(o.parent ?? "") ?? []), o]);
  const id = `try-${field}`;
  return (
    <div className={styles.field}>
      <label htmlFor={id} className={styles.fieldLabel}>
        {mt(`tryc.${field}` as MonasteryKey)}
      </label>
      <div className={styles.chips}>
        {values.length === 0 && <span className={step.note}>{mt("tryc.empty")}</span>}
        {values.map((v) => (
          <span key={v} className={styles.chip}>
            {label(v)}
            <button
              type="button"
              className={styles.chipRemove}
              aria-label={mt("tryc.remove", { name: label(v) })}
              onClick={() => onChange(values.filter((x) => x !== v))}
            >
              <X className={styles.chipIcon} aria-hidden />
            </button>
          </span>
        ))}
      </div>
      <select
        id={id}
        className={styles.select}
        value=""
        onChange={(e) => e.target.value && onChange([...values, e.target.value])}
      >
        <option value="">{mt("tryc.add")}</option>
        {[...groups.entries()].map(([parent, opts]) =>
          parent ? (
            <optgroup key={parent} label={words(parent)}>
              {opts.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </optgroup>
          ) : (
            opts.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))
          ),
        )}
      </select>
    </div>
  );
}

/** "sub 0.310 → 0.720 · intent off → 0.550": the components that changed. */
function why(before: Components, after: Components) {
  const show = (v: number | null) => (v === null ? mt("tryc.componentOff") : f3(v));
  return COMPONENTS.filter((k) => before[k] !== after[k])
    .map((k) => `${k} ${show(before[k])} → ${show(after[k])}`)
    .join(" · ");
}

function Moved({
  original,
  live,
  edited,
}: {
  original: Scored[];
  live: Scored[];
  edited: boolean;
}) {
  const m = useMemo(() => moves(original, live, TOP), [original, live]);
  const low = live.find((s) => s.noPosts)?.caUsed;
  const line = (x: Move) => (
    <li key={x.scored.row.creator}>
      {mt("tryc.moveLine", {
        name: x.scored.name,
        before: x.before,
        after: x.scored.rank,
        caBefore: f3(x.beforeCa),
        caAfter: f3(x.scored.caUsed),
      })}
      {why(x.beforeParts, x.scored.parts) && (
        <span className={styles.creatorNumbers}> — {why(x.beforeParts, x.scored.parts)}</span>
      )}
    </li>
  );
  return (
    <section className={step.block}>
      <h3 className={step.blockTitle}>{mt("tryc.movedTitle")}</h3>
      {!edited && <p className={step.note}>{mt("tryc.movedNone")}</p>}
      {edited && m.entered.length === 0 && m.left.length === 0 && (
        <p className={step.note}>{mt("tryc.movedSame")}</p>
      )}
      {edited && (m.entered.length > 0 || m.left.length > 0) && (
        <div className={styles.moved}>
          <div className={step.barGroup}>
            <p className={step.barGroupTitle}>{mt("tryc.entered")}</p>
            <ul className={step.list}>{m.entered.map(line)}</ul>
          </div>
          <div className={step.barGroup}>
            <p className={step.barGroupTitle}>{mt("tryc.left")}</p>
            <ul className={step.list}>{m.left.map(line)}</ul>
          </div>
        </div>
      )}
      {edited && low !== undefined && (
        <p className={step.note}>{mt("tryc.poolMin", { low: f3(low) })}</p>
      )}
    </section>
  );
}
