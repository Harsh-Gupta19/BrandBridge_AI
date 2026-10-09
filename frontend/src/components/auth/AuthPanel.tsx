import { useEffect, useState } from "react";

import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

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
    <div className="grid grid-cols-[7rem_1fr_auto] items-center gap-4 text-sm">
      <span className="text-panel-muted-foreground">{label}</span>
      <span className="h-1.5 overflow-hidden rounded-full bg-panel-foreground/15">
        <span
          className={cn(
            "block h-full rounded-full",
            tone === "brand" ? "bg-primary" : "bg-success",
          )}
          style={{ width: `${value * 100}%` }}
        />
      </span>
      <span className="font-semibold text-panel-foreground tabular-nums">{value.toFixed(2)}</span>
    </div>
  );
};

const SampleMatchCard = () => {
  return (
    <div className="rounded-2xl border border-panel-foreground/10 bg-panel-foreground/5 p-5 backdrop-blur-sm">
      <div className="flex items-start gap-4">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary font-bold text-primary-foreground">
          {trans("auth.panel.sampleMatch.initials")}
        </span>
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-panel-foreground">
            {trans("auth.panel.sampleMatch.name")}
          </p>
          <p className="text-sm text-panel-muted-foreground">
            {trans("auth.panel.sampleMatch.meta")}
          </p>
        </div>
        <span className="rounded-md bg-primary/20 px-2 py-0.5 text-sm font-bold text-primary tabular-nums">
          {sampleScores.overall.toFixed(2)}
        </span>
      </div>
      <div className="mt-6 grid gap-3">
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
      <p className="mt-5 border-t border-panel-foreground/10 pt-4 text-xs text-panel-muted-foreground">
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
    <div className="rounded-2xl border border-panel-foreground/10 bg-panel-foreground/5 p-5 backdrop-blur-sm">
      <p
        className={cn(
          "text-xs font-bold tracking-[0.2em] uppercase",
          tone === "brand" ? "text-primary" : "text-success",
        )}
      >
        {eyebrow}
      </p>
      <p className="mt-2 font-semibold text-panel-foreground">{flow}</p>
      <p className="mt-1 text-sm text-panel-muted-foreground">{question}</p>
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
      <div className="grid gap-3">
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
      className="relative hidden overflow-hidden bg-panel bg-[url(/images/auth/panel-bg.jpg)] bg-cover bg-center text-panel-foreground lg:sticky lg:top-0 lg:flex lg:h-svh lg:flex-col lg:justify-center lg:px-16 xl:px-20"
    >
      <div
        key={slide.id}
        aria-roledescription="slide"
        className="max-w-md animate-in duration-500 fade-in slide-in-from-bottom-2 motion-reduce:animate-none"
      >
        <p className="text-xs font-bold tracking-[0.2em] text-primary uppercase">
          {slide.eyebrow()}
        </p>
        <h2 className="mt-4 font-heading text-4xl leading-[1.1] font-extrabold tracking-tight text-balance">
          {slide.title()}
        </h2>
        <p className="mt-5 text-[15px] leading-relaxed text-panel-muted-foreground">
          {slide.body()}
        </p>
        {visual ? <div className="mt-10">{visual}</div> : null}
      </div>

      <div className="absolute bottom-10 flex gap-2">
        {slides.map((item, i) => (
          <button
            key={item.id}
            type="button"
            aria-label={trans("auth.panel.goToSlide", { number: i + 1, total: slides.length })}
            aria-current={i === index}
            onClick={() => setIndex(i)}
            className={cn(
              "h-1.5 rounded-full transition-all focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
              i === index
                ? "w-8 bg-primary"
                : "w-4 bg-panel-foreground/25 hover:bg-panel-foreground/40",
            )}
          />
        ))}
      </div>
    </aside>
  );
};
