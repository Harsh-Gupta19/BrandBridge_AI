import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Choice } from "../components/Choice";
import { HowItWorks } from "../components/NodeDetails";
import { NodeResults } from "../components/NodeResults";
import { PipelineDiagram } from "../components/PipelineDiagram";
import { TraceStepView } from "../components/TraceStepView";
import { STORY } from "../data/map";
import type { MapSection, SnapshotV10 } from "../data/types";
import type { View } from "../data/views";
import { mt } from "../strings";
import { Button } from "@/components/ui/button";

import styles from "./Presentation.module.scss";

interface PresentationProps {
  map: MapSection;
  snapshot: SnapshotV10;
  onExit: (lastId: string) => void;
  onOpenView: (view: View) => void;
}

type Track = "pipeline" | "caption";
type Show = "how" | "results";

// Full-screen walk through the map, one node per step (arrow keys, Esc to exit). Two tracks: the
// pipeline in story order ("How it works" by default), or the example caption's path.
export function Presentation({ map, snapshot, onExit, onOpenView }: PresentationProps) {
  const trace = snapshot.example_trace;
  const [track, setTrack] = useState<Track>("pipeline");
  const [show, setShow] = useState<Show>("how");
  const order =
    track === "caption" && trace
      ? trace.path
      : STORY.filter((id) => map.nodes.some((n) => n.id === id));
  const [index, setIndex] = useState(0);
  const step = track === "caption" ? trace?.steps.find((s) => s.node === order[index]) : undefined;
  const node = map.nodes.find((n) => n.id === order[index]) ?? map.nodes[0];
  const rootRef = useRef<HTMLDivElement>(null);
  const exitRef = useRef(onExit);
  exitRef.current = onExit;
  const idRef = useRef(node.id);
  idRef.current = node.id;

  const exit = useCallback(() => {
    if (document.fullscreenElement) void document.exitFullscreen?.().catch(() => undefined);
    exitRef.current(idRef.current);
  }, []);

  const move = useCallback(
    (step: number) => setIndex((i) => Math.min(order.length - 1, Math.max(0, i + step))),
    [order.length],
  );

  useEffect(() => {
    rootRef.current?.focus();
    const el = document.documentElement;
    let entered = false;
    if (el.requestFullscreen && !document.fullscreenElement) {
      el.requestFullscreen()
        .then(() => {
          entered = true;
        })
        .catch(() => undefined);
    }
    // Leaving browser full screen (its own Esc) also leaves presentation mode.
    const onChange = () => {
      if (entered && !document.fullscreenElement) exitRef.current(idRef.current);
    };
    const onKey = (e: KeyboardEvent) => {
      if (
        e.key === "ArrowRight" ||
        e.key === "ArrowDown" ||
        e.key === "PageDown" ||
        e.key === " "
      ) {
        e.preventDefault();
        move(1);
      } else if (e.key === "ArrowLeft" || e.key === "ArrowUp" || e.key === "PageUp") {
        e.preventDefault();
        move(-1);
      } else if (e.key === "Home") {
        setIndex(0);
      } else if (e.key === "End") {
        setIndex(order.length - 1);
      } else if (e.key === "Escape") {
        exit();
      }
    };
    document.addEventListener("fullscreenchange", onChange);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("fullscreenchange", onChange);
      window.removeEventListener("keydown", onKey);
    };
  }, [exit, move, order.length]);

  return (
    <div
      ref={rootRef}
      className={styles.root}
      role="dialog"
      aria-modal="true"
      aria-label={mt("map.present")}
      tabIndex={-1}
    >
      <div className={styles.topBar}>
        <span className={styles.step}>
          {mt("presentation.step", { n: index + 1, total: order.length })}
        </span>
        <span className={styles.keys}>{mt("presentation.keys")}</span>
        {trace && (
          <Choice
            value={track}
            label={mt("presentation.track")}
            onChange={(t) => {
              setTrack(t);
              setIndex(0);
            }}
            options={[
              { value: "pipeline", label: mt("presentation.trackPipeline") },
              { value: "caption", label: mt("presentation.trackCaption") },
            ]}
          />
        )}
        <Button variant="outline" onClick={exit}>
          <X aria-hidden />
          {mt("presentation.exit")}
        </Button>
      </div>
      <div className={styles.diagram}>
        <PipelineDiagram
          map={map}
          selected={node.id}
          compact
          path={track === "caption" ? trace?.path : undefined}
        />
      </div>
      <div className={styles.body}>
        <div className={styles.titleRow}>
          <h2 className={styles.title}>{node.label}</h2>
          {track === "pipeline" && (
            <Choice
              value={show}
              label={mt("details.how")}
              onChange={setShow}
              options={[
                { value: "how", label: mt("details.how") },
                { value: "results", label: mt("details.results") },
              ]}
            />
          )}
        </div>
        {step ? (
          <TraceStepView step={step} large />
        ) : show === "how" ? (
          <HowItWorks key={node.id} node={node} large />
        ) : (
          <NodeResults
            node={node}
            snapshot={snapshot}
            large
            onOpenView={(v) => {
              exit();
              onOpenView(v);
            }}
          />
        )}
      </div>
      <div className={styles.bottomBar}>
        <Button variant="ghost" size="lg" onClick={() => move(-1)} disabled={index === 0}>
          <ChevronLeft aria-hidden />
          {mt("presentation.previous")}
        </Button>
        <Button size="lg" onClick={() => move(1)} disabled={index === order.length - 1}>
          {mt("presentation.next")}
          <ChevronRight aria-hidden />
        </Button>
      </div>
    </div>
  );
}
