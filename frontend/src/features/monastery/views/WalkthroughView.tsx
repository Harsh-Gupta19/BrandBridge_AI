import { ChevronLeft, ChevronRight, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { Choice } from "../components/Choice";
import { count, words } from "../data/format";
import type { PrivatePack, SnapshotV10, WalkPost } from "../data/types";
import { mt, type MonasteryKey } from "../strings";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./WalkthroughView.module.scss";

const WALK_STEPS = [
  "raw",
  "removed",
  "links",
  "hashtags",
  "masks",
  "sections",
  "cut",
  "input",
] as const;
type WalkStepKey = (typeof WALK_STEPS)[number];

function Chips({ items, kind }: { items: string[]; kind?: "content" | "generic" | "disclosure" }) {
  if (!items.length) return <span className={common.mutedText}>{mt("trace.none")}</span>;
  return (
    <div className={styles.chips}>
      {items.map((t) => (
        <span key={t} className={mergeClassProp(styles.chip, kind && styles[`chip_${kind}`])}>
          {t}
        </span>
      ))}
    </div>
  );
}

function StepBody({ step, p }: { step: WalkStepKey; p: WalkPost }) {
  switch (step) {
    case "raw":
      return <pre className={styles.text}>{p.raw}</pre>;
    case "removed":
      return p.removed_lines.length ? (
        <ul className={styles.lines}>
          {p.removed_lines.map((r, i) => (
            <li key={`${i}-${r.text}`} className={styles.removed}>
              <span className={styles.struck}>{r.text}</span>
              <Badge variant="outline">{words(r.rule)}</Badge>
            </li>
          ))}
        </ul>
      ) : (
        <p className={common.mutedText}>{mt("walk.noneRemoved")}</p>
      );
    case "links":
      return (
        <div className={styles.stack}>
          {p.links.length ? (
            <ul className={styles.lines}>
              {p.links.map((l, i) => (
                <li key={`${i}-${l.domain}`}>
                  {mt("trace.link", { domain: l.domain, type: words(l.type) })}
                  {l.affiliate && ` · ${mt("trace.affiliate")}`}
                </li>
              ))}
            </ul>
          ) : (
            <p className={common.mutedText}>{mt("walk.noLinks")}</p>
          )}
          <p className={common.hint}>{mt("trace.bareLinks")}</p>
        </div>
      );
    case "hashtags":
      return (
        <div className={styles.stack}>
          <p className={styles.small}>{mt("trace.content")}</p>
          <Chips items={p.hashtags.content_segmented} kind="content" />
          <p className={styles.small}>{mt("trace.generic")}</p>
          <Chips items={p.hashtags.generic} kind="generic" />
          <p className={styles.small}>{mt("trace.disclosure")}</p>
          <Chips items={p.hashtags.disclosure} kind="disclosure" />
          <p className={styles.small}>{mt("walk.inline")}</p>
          <Chips items={p.hashtags.inline} />
        </div>
      );
    case "masks":
      return (
        <div className={styles.stack}>
          <p>{mt("trace.handles", { n: p.handles_masked })}</p>
          <p className={styles.small}>{mt("walk.body")}</p>
          <pre className={styles.text}>{p.body}</pre>
        </div>
      );
    case "sections":
      return (
        <div className={styles.stack}>
          <p className={styles.small}>{mt("trace.tagsSection")}</p>
          <Chips items={p.tags_section} />
          <p className={styles.small}>{mt("trace.linksSection")}</p>
          <Chips items={p.links_section} />
        </div>
      );
    case "cut":
      return (
        <div className={styles.stack}>
          <p>
            {mt("walk.budget", {
              used: p.budget.tokens_used,
              max: p.budget.max_tokens,
              body: p.budget.body_tokens,
            })}
          </p>
          {p.cut ? (
            <>
              <p>
                {mt("walk.cutAt", {
                  kept: count(p.cut.kept_chars),
                  total: count(p.cut.body_chars),
                })}
              </p>
              <p className={styles.small}>{mt("walk.dropped")}</p>
              <pre className={mergeClassProp(styles.text, styles.droppedText)}>{p.cut.dropped}</pre>
            </>
          ) : (
            <p className={common.mutedText}>{mt("trace.notCut")}</p>
          )}
        </div>
      );
    case "input":
      return (
        <div className={styles.stack}>
          <p className={styles.small}>{mt("walk.modelInput")}</p>
          <pre className={styles.mono}>{p.model_input}</pre>
          <p className={styles.small}>{mt("trace.languageInput")}</p>
          <pre className={styles.mono}>{p.language_input}</pre>
        </div>
      );
  }
}

function postLabel(p: WalkPost, i: number): string {
  const ref = p.handcheck_ref ?? p.ref ?? String(i + 1);
  const shows = Array.isArray(p.shows) ? p.shows.slice(0, 3).map(words).join(", ") : p.shows;
  return `${ref} · ${p.platform.toLowerCase()} · ${shows}`;
}

// Preprocessing walkthrough: one caption through preprocess_v2, step by step, like the hand check.
export function WalkthroughView({
  snapshot,
  pack,
}: {
  snapshot: SnapshotV10;
  pack: PrivatePack | null;
}) {
  const synthetic = snapshot.walkthrough?.examples ?? [];
  const [source, setSource] = useState<"pack" | "synthetic">(pack ? "pack" : "synthetic");
  const posts = source === "pack" && pack ? pack.walkthrough : synthetic;
  const [postIdx, setPostIdx] = useState(0);
  const [step, setStep] = useState(0);
  const p = posts[Math.min(postIdx, posts.length - 1)];
  const p2 = snapshot.phase2;
  if (!p) return <p className={common.hint}>{mt("walk.none")}</p>;
  const key = WALK_STEPS[step];

  return (
    <div className={styles.root}>
      {source === "pack" && (
        <div className={styles.banner} role="note">
          <TriangleAlert aria-hidden className={styles.bannerIcon} />
          <p>{mt("walk.bannerPack")}</p>
        </div>
      )}
      <Card>
        <CardHeader>
          <CardTitle>{mt("walk.title")}</CardTitle>
          <CardDescription>
            {source === "pack" ? mt("walk.packHint") : mt("walk.syntheticHint")}
          </CardDescription>
        </CardHeader>
        <CardContent className={styles.controls}>
          {pack && (
            <Choice
              value={source}
              label={mt("samples.source")}
              onChange={(v) => {
                setSource(v);
                setPostIdx(0);
                setStep(0);
              }}
              options={[
                { value: "pack", label: mt("walk.sourcePack") },
                { value: "synthetic", label: mt("samples.sourceSynthetic") },
              ]}
            />
          )}
          <Select
            value={String(postIdx)}
            onValueChange={(v) => {
              setPostIdx(Number(v));
              setStep(0);
            }}
          >
            <SelectTrigger className={styles.select} aria-label={mt("walk.post")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {posts.map((x, i) => (
                <SelectItem key={x.handcheck_ref ?? x.ref ?? i} value={String(i)}>
                  {postLabel(x, i)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardContent>
      </Card>

      <div className={styles.split}>
        <Card>
          <CardHeader className={styles.stepHeader}>
            <ol className={styles.steps}>
              {WALK_STEPS.map((s, i) => (
                <li key={s}>
                  <button
                    type="button"
                    aria-current={i === step ? "step" : undefined}
                    className={mergeClassProp(
                      styles.stepChip,
                      i < step && styles.stepDone,
                      i === step && styles.stepNow,
                    )}
                    onClick={() => setStep(i)}
                  >
                    {i + 1}. {mt(`walk.steps.${s}` as MonasteryKey)}
                  </button>
                </li>
              ))}
            </ol>
          </CardHeader>
          <CardContent className={styles.stepBody}>
            <h3 className={styles.stepTitle}>
              {mt("walk.stepOf", { n: step + 1, total: WALK_STEPS.length })}{" "}
              {mt(`walk.steps.${key}` as MonasteryKey)}
            </h3>
            <p className={common.hint}>{mt(`walk.explain.${key}` as MonasteryKey)}</p>
            <StepBody step={key} p={p} />
            <div className={styles.nav}>
              <Button
                variant="outline"
                size="sm"
                disabled={step === 0}
                onClick={() => setStep(step - 1)}
              >
                <ChevronLeft aria-hidden />
                {mt("follow.previous")}
              </Button>
              <Button
                size="sm"
                disabled={step === WALK_STEPS.length - 1}
                onClick={() => setStep(step + 1)}
              >
                {mt("follow.next")}
                <ChevronRight aria-hidden />
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card className={styles.stats}>
          <CardHeader>
            <CardTitle>{mt("walk.statsTitle")}</CardTitle>
          </CardHeader>
          <CardContent className={styles.statList}>
            <p className={styles.small}>{mt("walk.thisPost")}</p>
            <dl className={styles.dl}>
              <dt>{mt("walk.statRemoved")}</dt>
              <dd>{p.removed_lines.length}</dd>
              <dt>{mt("walk.statLinks")}</dt>
              <dd>{p.links.length}</dd>
              <dt>{mt("walk.statHandles")}</dt>
              <dd>{p.handles_masked}</dd>
              <dt>{mt("walk.statTokens")}</dt>
              <dd>
                {p.budget.tokens_used} / {p.budget.max_tokens}
                {p.budget.truncated && ` · ${mt("samples.cut")}`}
              </dd>
            </dl>
            {p2 && (
              <>
                <p className={styles.small}>{mt("walk.allPosts")}</p>
                <dl className={styles.dl}>
                  <dt>{mt("walk.handCheck")}</dt>
                  <dd>
                    {p2.hand_check.ok} / {p2.hand_check.posts}
                  </dd>
                  {p2.truncation
                    .filter((t) => t.split === "train")
                    .map((t) => (
                      <FragmentRow
                        key={t.platform}
                        label={mt("walk.cut256", { platform: t.platform })}
                        value={t.truncated_256}
                      />
                    ))}
                </dl>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function FragmentRow({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </>
  );
}
