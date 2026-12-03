import { History } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";

import { NeedsSection } from "../components/NeedsSection";
import { loadPrivatePack } from "../data/privatePack";
import { contentGroups, routeHash } from "../data/routes";
import { available, loadSnapshot } from "../data/snapshots";
import type { PrivatePack, Snapshot, SnapshotV10 } from "../data/types";
import { FIRST_V11_SNAPSHOT, snapshotLabel } from "../data/versions";
import type { View } from "../data/views";
import { mt, type MonasteryKey } from "../strings";
import { CreatorProfiles } from "./CreatorProfiles";
import { DataOverview } from "./DataOverview";
import { DecisionsView } from "./DecisionsView";
import { AblationsView } from "./details/AblationsView";
import { CalibrationView } from "./details/CalibrationView";
import { CostView } from "./details/CostView";
import { ExtensibilityView } from "./details/ExtensibilityView";
import { PreprocessingView } from "./details/PreprocessingView";
import { Leaderboards } from "./Leaderboards";
import { MapView } from "./MapView";
import { SamplesView } from "./SamplesView";
import { TaxonomyView } from "./TaxonomyView";
import { TestResults } from "./TestResults";
import { WalkthroughView } from "./WalkthroughView";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ContentExperiment.module.scss";

// "Try a caption" (D197): dev server only. In a build this branch is removed, so neither the
// view nor its request code is bundled.
const TryView = import.meta.env.DEV
  ? lazy(() => import("./TryView").then((m) => ({ default: m.TryView })))
  : null;

/** The content-understanding experiment: the map (landing) and every section of the earlier viewer. */
export function ContentExperiment({
  section,
  onOpen,
}: {
  section: View;
  onOpen: (v: View) => void;
}) {
  const newest = available.versions[available.versions.length - 1] ?? 0;
  const [version, setVersion] = useState(newest);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState<Error | null>(null);
  // Real-caption pack (D186): only under `npm run monastery`; null in any build.
  const [pack, setPack] = useState<PrivatePack | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    loadPrivatePack(ctrl.signal).then((p) => !ctrl.signal.aborted && setPack(p));
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    let live = true;
    setSnapshot(null);
    setError(null);
    loadSnapshot(version)
      .then((s) => live && setSnapshot(s))
      .catch((e: Error) => live && setError(e));
    return () => {
      live = false;
    };
  }, [version]);

  const s = snapshot as Partial<SnapshotV10> | null;
  const chosen = Object.fromEntries(
    Object.entries(s?.phase9?.selection.revised_D171 ?? {}).map(([d, x]) => [d, x.system]),
  );
  const superseded = newest >= FIRST_V11_SNAPSHOT && version < FIRST_V11_SNAPSHOT;

  return (
    <div className={styles.root}>
      <div className={styles.toolbar}>
        <nav aria-label={mt("nav.sections")} className={styles.sectionBar}>
          {contentGroups().map((g) => (
            <div key={g.key} className={styles.group}>
              <span className={styles.groupLabel}>{mt(`nav.${g.key}` as MonasteryKey)}</span>
              <div className={styles.groupLinks}>
                {g.views.map((v) => (
                  <a
                    key={v}
                    href={routeHash({ kind: "content", section: v })}
                    aria-current={v === section ? "page" : undefined}
                    className={mergeClassProp(
                      styles.sectionLink,
                      v === section && styles.sectionLinkCurrent,
                    )}
                  >
                    {mt(`views.${v}` as MonasteryKey)}
                  </a>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <Select value={String(version)} onValueChange={(v) => setVersion(Number(v))}>
          <SelectTrigger className={styles.versionSelect} aria-label={mt("app.snapshot")}>
            <SelectValue>{`v${version}`}</SelectValue>
          </SelectTrigger>
          <SelectContent>
            {[...available.versions].reverse().map((v) => (
              <SelectItem key={v} value={String(v)}>
                {snapshotLabel(v, newest)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {superseded && (
        <p className={styles.superseded}>
          <History className={styles.supersededIcon} aria-hidden />
          {mt("app.supersededNote", { version })}
        </p>
      )}

      <p className={common.hint}>
        {snapshot &&
          mt("app.generated", { date: snapshot.generated_at.slice(0, 10), phase: snapshot.phase })}
        {available.missing.length > 0 &&
          ` · ${mt("app.missing", { versions: available.missing.map((v) => `v${v}`).join(", ") })}`}
        {` · ${mt("app.privacy")}`}
      </p>

      {error && (
        <ErrorScreen
          error={error}
          title={mt("app.loadFailed")}
          onRetry={() => setVersion(version)}
        />
      )}
      {!error && !snapshot && <PageLoader label={mt("app.loading")} />}
      {snapshot && (
        <div className={styles.content}>
          {section === "map" && (
            <NeedsSection present={!!s?.map} version={version} needs={9}>
              {s?.map && <MapView map={s.map} snapshot={s as SnapshotV10} onOpenView={onOpen} />}
            </NeedsSection>
          )}
          {section === "taxonomy" && (
            <NeedsSection present={!!s?.taxonomy} version={version} needs={9}>
              {s?.taxonomy && <TaxonomyView taxonomy={s.taxonomy} />}
            </NeedsSection>
          )}
          {section === "data" && (
            <NeedsSection present={!!s?.data} version={version}>
              {s?.data && <DataOverview data={s.data} />}
            </NeedsSection>
          )}
          {section === "leaderboards" && (
            <NeedsSection present={!!s?.leaderboards} version={version}>
              {s?.leaderboards && <Leaderboards boards={s.leaderboards} chosen={chosen} />}
            </NeedsSection>
          )}
          {section === "test" && (
            <NeedsSection present={!!(s?.leaderboards && s.phase9)} version={version}>
              {s?.leaderboards && s.phase9 && <TestResults boards={s.leaderboards} p9={s.phase9} />}
            </NeedsSection>
          )}
          {section === "profiles" && (
            <NeedsSection present={!!s?.phase7} version={version}>
              {s?.phase7 && (
                <CreatorProfiles p7={s.phase7} testProfile={s.phase9?.test.creator_profiles} />
              )}
            </NeedsSection>
          )}
          {section === "decisions" && (
            <NeedsSection present={!!s?.decisions} version={version}>
              {s?.decisions && (
                <DecisionsView decisions={s.decisions} deviations={s.deviations ?? []} />
              )}
            </NeedsSection>
          )}
          {section === "try" && TryView && (
            <NeedsSection present={!!s?.map} version={version} needs={9}>
              {s?.map && (
                <Suspense fallback={<PageLoader label={mt("app.loading")} />}>
                  <TryView map={s.map} />
                </Suspense>
              )}
            </NeedsSection>
          )}
          {section === "samples" && (
            <NeedsSection present={!!s?.examples} version={version}>
              {s?.examples && (
                <SamplesView
                  examples={s.examples}
                  pack={pack}
                  selectedPredictions={!!s.examples_predicted_by}
                />
              )}
            </NeedsSection>
          )}
          {section === "walkthrough" && (
            <NeedsSection present={!!s?.walkthrough} version={version} needs={9}>
              {s?.walkthrough && <WalkthroughView snapshot={s as SnapshotV10} pack={pack} />}
            </NeedsSection>
          )}
          {section === "preprocessing" && (
            <NeedsSection present={!!s?.phase2?.signal_in_model_input} version={version}>
              {s?.phase2?.signal_in_model_input && <PreprocessingView p2={s.phase2} />}
            </NeedsSection>
          )}
          {section === "calibration" && (
            <NeedsSection present={!!s?.phase5?.chosen_calibration} version={version}>
              {s?.phase5?.chosen_calibration && (
                <CalibrationView
                  chosen={chosen}
                  calibration={s.phase5.chosen_calibration}
                  commercialModes={s.phase5.summary_v3.commercial_modes}
                />
              )}
            </NeedsSection>
          )}
          {section === "ablations" && (
            <NeedsSection present={!!s?.phase6?.error_codes} version={version}>
              {s?.phase6?.error_codes && <AblationsView p6={s.phase6} curve={s.learning_curve} />}
            </NeedsSection>
          )}
          {section === "extensibility" && (
            <NeedsSection present={!!s?.phase8?.fewshot} version={version}>
              {s?.phase8?.fewshot && <ExtensibilityView p8={s.phase8} />}
            </NeedsSection>
          )}
          {section === "cost" && (
            <NeedsSection present={!!s?.cost?.c1} version={version}>
              {s?.cost?.c1 && <CostView cost={s.cost} />}
            </NeedsSection>
          )}
        </div>
      )}
    </div>
  );
}
