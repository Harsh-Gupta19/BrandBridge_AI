import { useEffect, useState } from "react";

import { NeedsSection } from "./components/NeedsSection";
import { available, loadSnapshot } from "./data/snapshots";
import type { Snapshot, SnapshotV10 } from "./data/types";
import { VIEWS, viewFromHash, type View } from "./data/views";
import { mt, type MonasteryKey } from "./strings";
import { CreatorProfiles } from "./views/CreatorProfiles";
import { DataOverview } from "./views/DataOverview";
import { DecisionsView } from "./views/DecisionsView";
import { ExamplesView } from "./views/ExamplesView";
import { Leaderboards } from "./views/Leaderboards";
import { MapView } from "./views/MapView";
import { TaxonomyView } from "./views/TaxonomyView";
import { TestResults } from "./views/TestResults";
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

// Monastery: the standalone read-only viewer of the committed snapshots (D161, D178, D179).
export function MonasteryApp() {
  const newest = available.versions[available.versions.length - 1] ?? 0;
  const [version, setVersion] = useState(newest);
  const [view, setView] = useState<View>(() => viewFromHash(window.location.hash));
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [error, setError] = useState<Error | null>(null);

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
          <TabsContent value="examples">
            <NeedsSection present={!!s?.examples} version={version}>
              {s?.examples && <ExamplesView examples={s.examples} />}
            </NeedsSection>
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}
