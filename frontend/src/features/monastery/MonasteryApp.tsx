import { useEffect, useState } from "react";

import { Breadcrumb, type Crumb } from "./components/Breadcrumb";
import { DATASET_CARDS, experimentCard } from "./data/catalog";
import { parseRoute, routeHash, type Route } from "./data/routes";
import type { View } from "./data/views";
import { mt, type MonasteryKey } from "./strings";
import { ContentExperiment } from "./views/ContentExperiment";
import { DatasetView } from "./views/DatasetView";
import { ExperimentPlaceholder } from "./views/ExperimentPlaceholder";
import { HomeView } from "./views/HomeView";
import { MatchingV1 } from "./views/matching/MatchingV1";
import { MatchingV2 } from "./views/matching/MatchingV2";
import { FinalChoice } from "./views/final/FinalChoice";
import { TryCampaign } from "./views/final/TryCampaign";
import { MatchingV3 } from "./views/matching/MatchingV3";
import { ThemeToggle } from "@/components/ThemeToggle";

import styles from "./MonasteryApp.module.scss";

// Matching experiments whose five steps are built (the others show a placeholder).
const BUILT = new Set<string>(["matching-v1", "matching-v2", "matching-v3"]);

function crumbs(route: Route): Crumb[] {
  const home: Crumb = { label: mt("nav.home"), href: routeHash({ kind: "home" }) };
  switch (route.kind) {
    case "home":
      return [];
    case "dataset": {
      const d = DATASET_CARDS.find((c) => c.id === route.id) ?? DATASET_CARDS[0];
      return [home, { label: mt(d.title) }];
    }
    case "try":
      return [
        home,
        {
          label: mt(experimentCard("final").title),
          href: routeHash({ kind: "experiment", id: "final", step: "question" }),
        },
        { label: mt("tryc.title") },
      ];
    case "experiment":
      return BUILT.has(route.id)
        ? [
            home,
            {
              label: mt(experimentCard(route.id).title),
              href: routeHash({ kind: "experiment", id: route.id, step: "question" }),
            },
            { label: mt(`matching.${route.step}`) },
          ]
        : [home, { label: mt(experimentCard(route.id).title) }];
    case "content":
      return [
        home,
        {
          label: mt("experiments.contentTitle"),
          href: routeHash({ kind: "content", section: "map" }),
        },
        { label: mt(`views.${route.section}` as MonasteryKey) },
      ];
  }
}

// Monastery: the standalone read-only viewer of BrandBridge's research (D161, D178, D179;
// docs/monastery/MONASTERY_DESIGN.md). Home → experiment → section, one level at a time.
export function MonasteryApp() {
  const [route, setRoute] = useState<Route>(() => parseRoute(window.location.hash));

  useEffect(() => {
    // Links and the back button change the hash; follow it.
    const onHash = () => {
      setRoute(parseRoute(window.location.hash));
      window.scrollTo?.({ top: 0 });
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const openSection = (section: View) => {
    window.location.hash = routeHash({ kind: "content", section });
  };
  const trail = crumbs(route);
  const content = route.kind === "content" ? experimentCard("content") : null;

  return (
    <div className={styles.root}>
      <header className={styles.header}>
        <a href={routeHash({ kind: "home" })} className={styles.brand}>
          <span className={styles.title}>{mt("app.title")}</span>
          <span className={styles.subtitle}>{mt("app.subtitle")}</span>
        </a>
        <ThemeToggle />
      </header>

      {trail.length > 0 && <Breadcrumb items={trail} />}

      <main className={styles.main}>
        {route.kind === "home" && <HomeView />}
        {route.kind === "dataset" && <DatasetView id={route.id} />}
        {route.kind === "experiment" && route.id === "matching-v1" && (
          <MatchingV1 step={route.step} />
        )}
        {route.kind === "experiment" && route.id === "matching-v2" && (
          <MatchingV2 step={route.step} />
        )}
        {route.kind === "experiment" && route.id === "matching-v3" && (
          <MatchingV3 step={route.step} />
        )}
        {route.kind === "experiment" && route.id === "final" && <FinalChoice />}
        {route.kind === "try" && <TryCampaign />}
        {route.kind === "experiment" && !BUILT.has(route.id) && route.id !== "final" && (
          <ExperimentPlaceholder id={route.id} />
        )}
        {route.kind === "content" && content && (
          <>
            <div className={styles.experimentHead}>
              <h2 className={styles.experimentTitle}>{mt(content.title)}</h2>
              <p className={styles.experimentQuestion}>{mt(content.question)}</p>
            </div>
            <ContentExperiment section={route.section} onOpen={openSection} />
          </>
        )}
      </main>
    </div>
  );
}
