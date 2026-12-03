import { ChevronDown, ChevronUp, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import { effectiveTab, type DetailTab } from "../data/details";
import type { MapNode, SnapshotV10 } from "../data/types";
import type { View } from "../data/views";
import { mt } from "../strings";
import { NodeResults } from "./NodeResults";
import { StepDiagram } from "./StepDiagram";
import { TraceStepView } from "./TraceStepView";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./NodeDetails.module.scss";

// "How it works": 3–5 plain lines, a step diagram and an expandable deeper explanation.
export function HowItWorks({ node, large }: { node: MapNode; large?: boolean }) {
  const [more, setMore] = useState(false);
  const e = node.explain;
  if (!e) return <p className={common.hint}>{mt("details.pending")}</p>;
  return (
    <div className={mergeClassProp(styles.how, large && styles.howLarge)}>
      <ul className={styles.summary}>
        {e.summary.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {e.steps.length > 1 && <StepDiagram steps={e.steps} label={mt("details.steps")} />}
      {e.more.length > 0 && (
        <div className={styles.more}>
          <Button variant="ghost" size="sm" aria-expanded={more} onClick={() => setMore((m) => !m)}>
            {more ? <ChevronUp aria-hidden /> : <ChevronDown aria-hidden />}
            {more ? mt("details.less") : mt("details.more")}
          </Button>
          {more && e.more.map((p) => <p key={p}>{p}</p>)}
        </div>
      )}
    </div>
  );
}

interface NodeDetailsProps {
  node: MapNode;
  snapshot: SnapshotV10;
  tab: DetailTab;
  onTab: (tab: DetailTab) => void;
  onClose: () => void;
  onOpenView: (view: View) => void;
  /** Shown above the tabs while following the caption. */
  stepper?: ReactNode;
}

// A node's details below the diagram: How it works · Results · This caption.
export function NodeDetails({
  node,
  snapshot,
  tab,
  onTab,
  onClose,
  onOpenView,
  stepper,
}: NodeDetailsProps) {
  const trace = snapshot.example_trace;
  const step = trace?.steps.find((s) => s.node === node.id);
  const shown = effectiveTab(tab, node.id, trace);
  return (
    <section className={styles.root} aria-label={node.label}>
      <div className={styles.header}>
        <h2 className={styles.title}>{node.label}</h2>
        <Button variant="ghost" size="icon" aria-label={mt("map.closePanel")} onClick={onClose}>
          <X aria-hidden />
        </Button>
      </div>
      {stepper}
      <Tabs value={shown} onValueChange={(v) => onTab(v as DetailTab)}>
        <TabsList>
          <TabsTrigger value="how">{mt("details.how")}</TabsTrigger>
          <TabsTrigger value="results">{mt("details.results")}</TabsTrigger>
          {step && <TabsTrigger value="caption">{mt("details.caption")}</TabsTrigger>}
        </TabsList>
        <TabsContent value="how" className={styles.tab}>
          <HowItWorks key={node.id} node={node} />
        </TabsContent>
        <TabsContent value="results" className={styles.tab}>
          <NodeResults node={node} snapshot={snapshot} onOpenView={onOpenView} wide />
        </TabsContent>
        {step && (
          <TabsContent value="caption" className={styles.tab}>
            <TraceStepView step={step} />
          </TabsContent>
        )}
      </Tabs>
    </section>
  );
}
