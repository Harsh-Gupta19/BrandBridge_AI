import { useEffect, useState } from "react";

import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./AuthPanel.module.scss";

const ROTATE_EVERY_MS = 8000;

// Illustrative numbers for the sample match card (not live data).
const sampleScores = { overall: 0.78, forBrand: 0.81, forCreator: 0.75 };

interface ScoreBarProps {
  label: string;
  value: number;
  tone: "brand" | "creator";
}

const ScoreBar = ({ label, value, tone }: ScoreBarProps) => {
  return (
    <div className={styles.scoreRow}>
      <span className={styles.scoreLabel}>{label}</span>
      <span className={styles.scoreTrack}>
        <span
          className={mergeClassProp(
            styles.scoreFill,
            tone === "brand" ? styles.toneBrand : styles.toneCreator,
          )}
          style={{ width: `${value * 100}%` }}
        />
      </span>
      <span className={styles.scoreValue}>{value.toFixed(2)}</span>
    </div>
  );
};

const SampleMatchCard = () => {
  return (
    <div className={styles.glassCard}>
      <div className={styles.matchHeader}>
        <span className={styles.matchAvatar}>
          {trans("auth.panel.sampleMatch.initials")}
        </span>
        <div className={styles.matchText}>
          <p className={styles.matchName}>
            {trans("auth.panel.sampleMatch.name")}
          </p>
          <p className={styles.matchMeta}>
            {trans("auth.panel.sampleMatch.meta")}
          </p>
        </div>
        <span className={styles.matchScore}>
          {sampleScores.overall.toFixed(2)}
        </span>
      </div>
      <div className={styles.scoreList}>
        <ScoreBar
          label={trans("auth.panel.sampleMatch.forBrand")}
          value={sampleScores.forBrand}
          tone="brand"
        />
        <ScoreBar
          label={trans("auth.panel.sampleMatch.forCreator")}
          value={sampleScores.forCreator}
          tone="creator"
        />
      </div>
      <p className={styles.matchNote}>
        {trans("auth.panel.sampleMatch.note")}
      </p>
    </div>
  );
};

interface DirectionCardProps {
  eyebrow: string;
  flow: string;
  question: string;
  tone: "brand" | "creator";
}

const DirectionCard = ({ eyebrow, flow, question, tone }: DirectionCardProps) => {
  return (
    <div className={styles.glassCard}>
      <p
        className={mergeClassProp(
          styles.directionEyebrow,
          tone === "brand" ? styles.toneBrandText : styles.toneCreatorText,
        )}
      >
        {eyebrow}
      </p>
      <p className={styles.directionFlow}>{flow}</p>
      <p className={styles.directionQuestion}>{question}</p>
    </div>
  );
};

const slides = [
  {
    id: "twoSided",
    eyebrow: () => trans("auth.panel.twoSided.eyebrow"),
    title: () => trans("auth.panel.twoSided.title"),
    body: () => trans("auth.panel.twoSided.body"),
    visual: () => <SampleMatchCard />,
  },
  {
    id: "twoDirections",
    eyebrow: () => trans("auth.panel.twoDirections.eyebrow"),
    title: () => trans("auth.panel.twoDirections.title"),
    body: () => trans("auth.panel.twoDirections.body"),
    visual: () => (
      <div className={styles.directionList}>
        <DirectionCard
          tone="brand"
          eyebrow={trans("auth.panel.twoDirections.brandEyebrow")}
          flow={trans("auth.panel.twoDirections.brandFlow")}
          question={trans("auth.panel.twoDirections.brandQuestion")}
        />
        <DirectionCard
          tone="creator"
          eyebrow={trans("auth.panel.twoDirections.creatorEyebrow")}
          flow={trans("auth.panel.twoDirections.creatorFlow")}
          question={trans("auth.panel.twoDirections.creatorQuestion")}
        />
      </div>
    ),
  },
  {
    id: "explainable",
    eyebrow: () => trans("auth.panel.explainable.eyebrow"),
    title: () => trans("auth.panel.explainable.title"),
    body: () => trans("auth.panel.explainable.body"),
    visual: () => null,
  },
];

const prefersReducedMotion = () => {
  return (
    typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
  );
};

// Navy brand panel shown beside the auth forms on large screens. Rotates through three highlights;
// pauses while hovered/focused and doesn't auto-rotate for users who prefer reduced motion.
export const AuthPanel = () => {
  const [index, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (paused || prefersReducedMotion()) return;
    const timer = window.setInterval(
      () => setIndex((i) => (i + 1) % slides.length),
      ROTATE_EVERY_MS,
    );
    return () => window.clearInterval(timer);
  }, [paused]);

  const slide = slides[index];
  const visual = slide.visual();

  return (
    <aside
      aria-roledescription="carousel"
      aria-label={trans("auth.panel.slidesLabel")}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className={styles.root}
    >
      <div
        key={slide.id}
        aria-roledescription="slide"
        className={styles.slide}
      >
        <p className={styles.slideEyebrow}>
          {slide.eyebrow()}
        </p>
        <h2 className={styles.slideTitle}>
          {slide.title()}
        </h2>
        <p className={styles.slideBody}>
          {slide.body()}
        </p>
        {visual ? <div className={styles.slideVisual}>{visual}</div> : null}
      </div>

      <div className={styles.dots}>
        {slides.map((item, i) => (
          <button
            key={item.id}
            type="button"
            aria-label={trans("auth.panel.goToSlide", { number: i + 1, total: slides.length })}
            aria-current={i === index}
            onClick={() => setIndex(i)}
            className={mergeClassProp(styles.dot, i === index && styles.dotActive)}
          />
        ))}
      </div>
    </aside>
  );
};
