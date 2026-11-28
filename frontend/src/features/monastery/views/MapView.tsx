import {
  ChevronLeft,
  ChevronRight,
  Footprints,
  Maximize2,
  Presentation as PresentationIcon,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { NodeDetails } from "../components/NodeDetails";
import { PipelineDiagram } from "../components/PipelineDiagram";
import { StageList } from "../components/StageList";
import type { DetailTab } from "../data/details";
import type { MapSection, SnapshotV10 } from "../data/types";
import { useNarrow } from "../data/useNarrow";
import type { View } from "../data/views";
import { mt } from "../strings";
import { Presentation } from "./Presentation";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import common from "@/common.module.scss";

import styles from "./MapView.module.scss";

interface MapViewProps {
  map: MapSection;
  snapshot: SnapshotV10;
  onOpenView: (view: View) => void;
}

const ZOOMS = [1, 1.25, 1.5, 1.75, 2];
const DETAILS_PEEK = 260; // px of the details kept in view after selecting a node

// The home view: the pipeline in six stages; a node's details (or the caption's walk) below it.
export function MapView({ map, snapshot, onOpenView }: MapViewProps) {
  const trace = snapshot.example_trace;
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState<DetailTab>("how");
  const [following, setFollowing] = useState(false);
  const [presenting, setPresenting] = useState(false);
  const [zoom, setZoom] = useState(0);
  const narrow = useNarrow();
  const detailsRef = useRef<HTMLDivElement>(null);
  const node = map.nodes.find((n) => n.id === selected) ?? null;
  const path = following && trace ? trace.path : undefined;
  const step = path && selected ? path.indexOf(selected) : -1;

  const close = () => {
    setSelected(null);
    setFollowing(false);
  };

  useEffect(() => {
    if (!selected) return;
    // Scroll only far enough to show the start of the details, so the diagram stays in view.
    const top = detailsRef.current?.getBoundingClientRect().top;
    const room = window.innerHeight - DETAILS_PEEK;
    if (top !== undefined && top > room) window.scrollBy?.({ top: top - room, behavior: "smooth" });
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected]);

  const follow = () => {
    if (!trace) return;
    if (following) return close();
    setFollowing(true);
    setSelected(trace.path[0]);
    setTab("caption");
  };
  const goStep = (i: number) => {
    if (!trace) return;
    setSelected(trace.path[Math.min(trace.path.length - 1, Math.max(0, i))]);
    setTab("caption");
  };

  const stepper = path ? (
    <div className={styles.stepper}>
      <Button variant="outline" size="sm" onClick={() => goStep(step - 1)} disabled={step <= 0}>
        <ChevronLeft aria-hidden />
        {mt("follow.previous")}
      </Button>
      <span className={styles.stepLabel}>
        {step >= 0
          ? mt("follow.step", { n: step + 1, total: path.length, name: node?.label ?? "" })
          : mt("details.notOnPath")}
      </span>
      <Button size="sm" onClick={() => goStep(step + 1)} disabled={step >= path.length - 1}>
        {mt("follow.next")}
        <ChevronRight aria-hidden />
      </Button>
    </div>
  ) : undefined;

  return (
    <div className={styles.root}>
      <Card>
        <CardHeader className={styles.header}>
          <div className={common.textColumn}>
            <CardTitle>{mt("map.title")}</CardTitle>
            <CardDescription>{mt("map.hint")}</CardDescription>
          </div>
          <div className={styles.tools}>
            {!narrow && (
              <>
                <Button
                  variant="outline"
                  size="icon"
                  aria-label={mt("map.zoomOut")}
                  disabled={zoom === 0}
                  onClick={() => setZoom((z) => Math.max(0, z - 1))}
                >
                  <ZoomOut aria-hidden />
                </Button>
                <Button
                  variant="outline"
                  size="icon"
                  aria-label={mt("map.fit")}
                  disabled={zoom === 0}
                  onClick={() => setZoom(0)}
                >
                  <Maximize2 aria-hidden />
                </Button>
                <Button
                  variant="outline"
                  size="icon"
                  aria-label={mt("map.zoomIn")}
                  disabled={zoom === ZOOMS.length - 1}
                  onClick={() => setZoom((z) => Math.min(ZOOMS.length - 1, z + 1))}
                >
                  <ZoomIn aria-hidden />
                </Button>
              </>
            )}
            {trace && (
              <Button variant={following ? "secondary" : "outline"} onClick={follow}>
                <Footprints aria-hidden />
                {following ? mt("follow.stop") : mt("follow.start")}
              </Button>
            )}
            <Button onClick={() => setPresenting(true)}>
              <PresentationIcon aria-hidden />
              {mt("map.present")}
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {narrow ? (
            <StageList map={map} selected={selected} onSelect={setSelected} path={path} />
          ) : (
            <PipelineDiagram
              map={map}
              selected={selected}
              onSelect={setSelected}
              zoom={ZOOMS[zoom]}
              path={path}
            />
          )}
          {map.notes.map((n) => (
            <p key={n} className={common.hint}>
              {n}
            </p>
          ))}
        </CardContent>
      </Card>

      <div ref={detailsRef} className={styles.details}>
        {node && (
          <NodeDetails
            node={node}
            snapshot={snapshot}
            tab={tab}
            onTab={setTab}
            onClose={close}
            onOpenView={onOpenView}
            stepper={
              stepper && (
                <div className={styles.followBox}>
                  <p className={styles.followHint}>
                    {mt("follow.hint")} {mt("follow.bareLinks")}
                  </p>
                  {stepper}
                </div>
              )
            }
          />
        )}
      </div>

      {presenting && (
        <Presentation
          map={map}
          snapshot={snapshot}
          onOpenView={onOpenView}
          onExit={(last) => {
            setPresenting(false);
            setSelected(last);
          }}
        />
      )}
    </div>
  );
}
