import { lazy, Suspense, useEffect, useState } from "react";

import { NeedsSection } from "./components/NeedsSection";
import { available, loadSnapshot } from "./data/snapshots";
import { loadPrivatePack } from "./data/privatePack";
import type { PrivatePack, Snapshot, SnapshotV10 } from "./data/types";
import { VIEWS, viewFromHash, type View } from "./data/views";
import { mt, type MonasteryKey } from "./strings";
import { CreatorProfiles } from "./views/CreatorProfiles";
import { DataOverview } from "./views/DataOverview";
import { DecisionsView } from "./views/DecisionsView";
import { Leaderboards } from "./views/Leaderboards";
import { AblationsView } from "./views/details/AblationsView";
import { CalibrationView } from "./views/details/CalibrationView";
import { CostView } from "./views/details/CostView";
import { ExtensibilityView } from "./views/details/ExtensibilityView";
import { PreprocessingView } from "./views/details/PreprocessingView";
import { MapView } from "./views/MapView";
import { SamplesView } from "./views/SamplesView";
import { TaxonomyView } from "./views/TaxonomyView";
import { TestResults } from "./views/TestResults";
import { WalkthroughView } from "./views/WalkthroughView";
import { ErrorScreen } from "@/components/ErrorScreen";
import { PageLoader } from "@/components/PageLoader";
import { ThemeToggle } from "@/components/ThemeToggle";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import common from "@/common.module.scss";

import styles from "./MonasteryApp.module.scss";

// "Try a caption" (D197): dev server only. In a build this branch is removed, so neither the
// view nor its request code is bundled.
const TryView = import.meta.env.DEV
  ? lazy(() => import("./views/TryView").then((m) => ({ default: m.TryView })))
  : null;

// Monastery: the standalone read-only viewer of the committed snapshots (D161, D178, D179).
export function MonasteryApp() {
  const newest = available.versions[available.versions.length - 1] ?? 0;
  const [version, setVersion] = useState(newest);
  const [view, setView] = useState<View>(() => viewFromHash(window.location.hash));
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

  useEffect(() => {
    // Links and the back button change the hash; follow it.
    const onHash = () => setView(viewFromHash(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const changeView = (next: string) => {
    setView(next as View);
    window.history.replaceState(null, "", `#${next}`);
    window.scrollTo?.({ top: 0 });
  };

  const s = snapshot as Partial<SnapshotV10> | null;
  const chosen = Object.fromEntries(
    Object.entries(s?.phase9?.selection.revised_D171 ?? {}).map(([d, x]) => [d, x.system]),
  );

  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <div className={common.textColumn}>
          <h1 className={styles.title}>{mt("app.title")}</h1>
          <p className={common.mutedText}>{mt("app.subtitle")}</p>
        </div>
        <div className={styles.headerControls}>
          <Select value={String(version)} onValueChange={(v) => setVersion(Number(v))}>
            <SelectTrigger className={styles.versionSelect} aria-label={mt("app.snapshot")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[...available.versions].reverse().map((v) => (
                <SelectItem key={v} value={String(v)}>
                  {mt("app.snapshotOption", { version: v })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <ThemeToggle />
        </div>
      </header>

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
        <Tabs value={view} onValueChange={changeView} className={styles.tabs}>
          <TabsList className={styles.tabList}>
            {VIEWS.map((v) => (
              <TabsTrigger key={v} value={v}>
                {mt(`views.${v}` as MonasteryKey)}
              </TabsTrigger>
            ))}
          </TabsList>
          <TabsContent value="map">
            <NeedsSection present={!!s?.map} version={version} needs={9}>
              {s?.map && (
                <MapView map={s.map} snapshot={s as SnapshotV10} onOpenView={changeView} />
              )}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="taxonomy">
            <NeedsSection present={!!s?.taxonomy} version={version} needs={9}>
              {s?.taxonomy && <TaxonomyView taxonomy={s.taxonomy} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="data">
            <NeedsSection present={!!s?.data} version={version}>
              {s?.data && <DataOverview data={s.data} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="leaderboards">
            <NeedsSection present={!!s?.leaderboards} version={version}>
              {s?.leaderboards && <Leaderboards boards={s.leaderboards} chosen={chosen} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="test">
            <NeedsSection present={!!(s?.leaderboards && s.phase9)} version={version}>
              {s?.leaderboards && s.phase9 && <TestResults boards={s.leaderboards} p9={s.phase9} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="profiles">
            <NeedsSection present={!!s?.phase7} version={version}>
              {s?.phase7 && (
                <CreatorProfiles p7={s.phase7} testProfile={s.phase9?.test.creator_profiles} />
              )}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="decisions">
            <NeedsSection present={!!s?.decisions} version={version}>
              {s?.decisions && (
                <DecisionsView decisions={s.decisions} deviations={s.deviations ?? []} />
              )}
            </NeedsSection>
          </TabsContent>
          {TryView && (
            <TabsContent value="try">
              <NeedsSection present={!!s?.map} version={version} needs={9}>
                {s?.map && (
                  <Suspense fallback={<PageLoader label={mt("app.loading")} />}>
                    <TryView map={s.map} />
                  </Suspense>
                )}
              </NeedsSection>
            </TabsContent>
          )}
          <TabsContent value="samples">
            <NeedsSection present={!!s?.examples} version={version}>
              {s?.examples && (
                <SamplesView
                  examples={s.examples}
                  pack={pack}
                  selectedPredictions={!!s.examples_predicted_by}
                />
              )}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="walkthrough">
            <NeedsSection present={!!s?.walkthrough} version={version} needs={9}>
              {s?.walkthrough && <WalkthroughView snapshot={s as SnapshotV10} pack={pack} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="preprocessing">
            <NeedsSection present={!!s?.phase2?.signal_in_model_input} version={version}>
              {s?.phase2?.signal_in_model_input && <PreprocessingView p2={s.phase2} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="calibration">
            <NeedsSection present={!!s?.phase5?.chosen_calibration} version={version}>
              {s?.phase5?.chosen_calibration && (
                <CalibrationView
                  chosen={chosen}
                  calibration={s.phase5.chosen_calibration}
                  commercialModes={s.phase5.summary_v3.commercial_modes}
                />
              )}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="ablations">
            <NeedsSection present={!!s?.phase6?.error_codes} version={version}>
              {s?.phase6?.error_codes && <AblationsView p6={s.phase6} curve={s.learning_curve} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="extensibility">
            <NeedsSection present={!!s?.phase8?.fewshot} version={version}>
              {s?.phase8?.fewshot && <ExtensibilityView p8={s.phase8} />}
            </NeedsSection>
          </TabsContent>
          <TabsContent value="cost">
            <NeedsSection present={!!s?.cost?.c1} version={version}>
              {s?.cost?.c1 && <CostView cost={s.cost} />}
            </NeedsSection>
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
