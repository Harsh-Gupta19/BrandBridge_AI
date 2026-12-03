import { ArrowDown } from "lucide-react";
import { Fragment } from "react";

import { REFERENCE, SELECTED, STAGES } from "../data/map";
import type { MapSection } from "../data/types";
import { mt, type MonasteryKey } from "../strings";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./StageList.module.scss";

interface StageListProps {
  map: MapSection;
  selected: string | null;
  onSelect: (id: string) => void;
  path?: string[];
}

// The pipeline on a narrow screen: one stage under the other, each part a button.
export function StageList({ map, selected, onSelect, path }: StageListProps) {
  const byId = Object.fromEntries(map.nodes.map((n) => [n.id, n]));
  const onPath = new Set(path ?? []);
  return (
    <ol className={styles.list} aria-label={mt("map.stackLabel")}>
      {STAGES.map((stage, i) => (
        <Fragment key={stage.key}>
          <li className={styles.stage}>
            <h3 className={styles.header}>{mt(`map.stages.${stage.key}` as MonasteryKey)}</h3>
            <div className={styles.nodes}>
              {stage.nodes.map((id) => {
                const node = byId[id];
                if (!node) return null;
                return (
                  <button
                    key={id}
                    type="button"
                    data-node={id}
                    aria-pressed={selected === id}
                    onClick={() => onSelect(id)}
                    className={mergeClassProp(
                      styles.node,
                      SELECTED.has(id) && styles.nodeChosen,
                      REFERENCE.has(id) && styles.nodeReference,
                      onPath.size > 0 && !onPath.has(id) && styles.nodeOffPath,
                      selected === id && styles.nodeSelected,
                    )}
                  >
                    <span>{node.label}</span>
                    {node.chosen && <span className={styles.tag}>{node.chosen}</span>}
                    {REFERENCE.has(id) && (
                      <span className={styles.reference}>{mt("map.referenceOnly")}</span>
                    )}
                  </button>
                );
              })}
            </div>
          </li>
          {i < STAGES.length - 1 && (
            <li className={styles.arrow} aria-hidden>
              <ArrowDown />
            </li>
          )}
        </Fragment>
      ))}
    </ol>
  );
}
