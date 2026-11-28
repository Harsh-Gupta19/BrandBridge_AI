import { ChevronLeft, ChevronRight, Play, ServerOff } from "lucide-react";
import { useRef, useState } from "react";

import { Choice } from "../components/Choice";
import { PipelineDiagram } from "../components/PipelineDiagram";
import { FinalBadge, TraceStepView } from "../components/TraceStepView";
import { words } from "../data/format";
import {
  MAX_CAPTION,
  parseHashtags,
  predictCaption,
  TRY_COMMAND,
  TRY_EXAMPLES,
  type TryResult,
} from "../data/tryCaption";
import type { MapSection } from "../data/types";
import { mt, type MonasteryKey } from "../strings";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import common from "@/common.module.scss";

import styles from "./TryView.module.scss";

const DIMS = [
  "category",
  "subcategory",
  "subject_tags",
  "editorial_format",
  "intent",
  "commercial_intent",
  "language",
];

// "Try a caption" (dev mode only, D197): type a caption, run it through the selected pipeline on
// the local server, and walk its path on the map like "Follow one caption".
export function TryView({ map }: { map: MapSection }) {
  const [caption, setCaption] = useState("");
  const [platform, setPlatform] = useState<"instagram" | "youtube">("instagram");
  const [hashtags, setHashtags] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TryResult | null>(null);
  const [step, setStep] = useState(0);
  const abort = useRef<AbortController | null>(null);

  const run = async () => {
    abort.current?.abort();
    const ctrl = new AbortController();
    abort.current = ctrl;
    setBusy(true);
    try {
      const r = await predictCaption(
        { caption, platform, hashtags: parseHashtags(hashtags) },
        ctrl.signal,
      );
      if (!ctrl.signal.aborted) {
        setResult(r);
        setStep(0);
      }
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  };

  const trace = result?.kind === "ok" ? result.trace : null;
  const node = trace?.path[step];
  const current = trace?.steps.find((s) => s.node === node);
  const label = map.nodes.find((n) => n.id === node)?.label ?? node ?? "";

  return (
    <div className={styles.root}>
      <Card>
        <CardHeader>
          <CardTitle>{mt("try.title")}</CardTitle>
          <CardDescription>{mt("try.hint")}</CardDescription>
        </CardHeader>
        <CardContent className={styles.form}>
          <Textarea
            value={caption}
            maxLength={MAX_CAPTION}
            rows={6}
            placeholder={mt("try.placeholder")}
            aria-label={mt("try.caption")}
            className={styles.textarea}
            onChange={(e) => setCaption(e.target.value)}
          />
          <div className={styles.row}>
            <Choice
              value={platform}
              label={mt("samples.platform")}
              onChange={setPlatform}
              options={[
                { value: "instagram", label: mt("platform.instagram") },
                { value: "youtube", label: mt("platform.youtube") },
              ]}
            />
            <Input
              className={styles.hashtags}
              value={hashtags}
              placeholder={mt("try.hashtags")}
              aria-label={mt("try.hashtags")}
              onChange={(e) => setHashtags(e.target.value)}
            />
            <span className={styles.counter}>
              {mt("try.counter", { n: caption.length, max: MAX_CAPTION })}
            </span>
            <Button onClick={run} disabled={busy || !caption.trim()}>
              {busy ? <Spinner /> : <Play aria-hidden />}
              {mt("try.run")}
            </Button>
          </div>
          <div className={styles.row}>
            <span className={common.mutedText}>{mt("try.examples")}</span>
            {TRY_EXAMPLES.map((ex) => (
              <Button
                key={ex.id}
                variant="outline"
                size="sm"
                onClick={() => {
                  setCaption(ex.caption);
                  setPlatform(ex.platform);
                  setHashtags((ex.hashtags ?? []).join(", "));
                }}
              >
                {mt(`try.example.${ex.id}` as MonasteryKey)}
              </Button>
            ))}
          </div>
        </CardContent>
      </Card>

      {result?.kind === "offline" && (
        <Alert>
          <ServerOff aria-hidden />
          <AlertTitle>{mt("try.offline")}</AlertTitle>
          <AlertDescription>
            {mt("try.offlineHint")} <code className={styles.code}>{TRY_COMMAND}</code>
          </AlertDescription>
        </Alert>
      )}
      {result?.kind === "invalid" && (
        <Alert variant="destructive">
          <AlertTitle>{mt("try.invalid", { fields: result.fields.join(", ") })}</AlertTitle>
        </Alert>
      )}
      {result?.kind === "failed" && (
        <Alert variant="destructive">
          <AlertTitle>{mt("try.failed")}</AlertTitle>
        </Alert>
      )}

      {trace && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>{mt("try.summary")}</CardTitle>
              <CardDescription>{trace.notes.join(" ")}</CardDescription>
            </CardHeader>
            <CardContent className={styles.summary}>
              {DIMS.map((d) => (
                <div key={d} className={styles.summaryRow}>
                  <span className={styles.summaryDim}>{words(d)}</span>
                  {trace.final[d] && <FinalBadge f={trace.final[d]} />}
                </div>
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardContent className={styles.diagram}>
              <PipelineDiagram
                map={map}
                selected={node ?? null}
                path={trace.path}
                onSelect={(id) => {
                  const i = trace.path.indexOf(id);
                  if (i >= 0) setStep(i);
                }}
              />
            </CardContent>
          </Card>
          <section className={styles.walk} aria-label={label}>
            <div className={styles.stepper}>
              <Button
                variant="outline"
                size="sm"
                disabled={step === 0}
                onClick={() => setStep(step - 1)}
              >
                <ChevronLeft aria-hidden />
                {mt("follow.previous")}
              </Button>
              <span className={styles.stepLabel}>
                {mt("follow.step", { n: step + 1, total: trace.path.length, name: label })}
              </span>
              <Button
                size="sm"
                disabled={step >= trace.path.length - 1}
                onClick={() => setStep(step + 1)}
              >
                {mt("follow.next")}
                <ChevronRight aria-hidden />
              </Button>
            </div>
            {current && <TraceStepView step={current} />}
          </section>
        </>
      )}
    </div>
  );
}
