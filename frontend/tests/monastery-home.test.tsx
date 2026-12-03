import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EXPERIMENT_CARDS, STORY_LINE } from "@/features/monastery/data/catalog";
import { parseRoute, routeHash } from "@/features/monastery/data/routes";
import { snapshotLabel } from "@/features/monastery/data/versions";
import { HomeView } from "@/features/monastery/views/HomeView";

describe("Monastery routes", () => {
  it("parses nested routes and keeps old flat links working", () => {
    expect(parseRoute("")).toEqual({ kind: "home" });
    expect(parseRoute("#/")).toEqual({ kind: "home" });
    expect(parseRoute("#/experiments/content")).toEqual({ kind: "content", section: "map" });
    expect(parseRoute("#/experiments/content/leaderboards")).toEqual({
      kind: "content",
      section: "leaderboards",
    });
    expect(parseRoute("#/experiments/matching-v2")).toEqual({
      kind: "experiment",
      id: "matching-v2",
      step: "question",
    });
    expect(parseRoute("#/datasets/matching")).toEqual({ kind: "dataset", id: "matching" });
    expect(parseRoute("#taxonomy")).toEqual({ kind: "content", section: "taxonomy" });
    expect(parseRoute("#examples")).toEqual({ kind: "content", section: "samples" });
    expect(parseRoute("#/nowhere")).toEqual({ kind: "home" });
  });

  it("round-trips every route through its hash", () => {
    for (const card of EXPERIMENT_CARDS) {
      expect(parseRoute(routeHash(card.route))).toEqual(card.route);
    }
  });
});

describe("Monastery home", () => {
  it("shows the datasets and the experiments in story order", () => {
    render(<HomeView />);
    const items = screen.getAllByRole("listitem");
    const order = [
      "Content understanding",
      "Matching v1",
      "Matching v2",
      "Matching v3",
      "Final choice",
    ];
    expect(items).toHaveLength(order.length);
    order.forEach((title, i) => expect(items[i]).toHaveTextContent(title));
    expect(screen.getByText("Labelled captions (dataset v1)")).toBeInTheDocument();
    expect(screen.getByText("Yes: CF2 replicated on the 60 test campaigns.")).toBeInTheDocument();
    expect(STORY_LINE).toEqual(["matching-v1", "matching-v2", "matching-v3", "final"]);
  });
});

describe("Snapshot labels", () => {
  it("marks v12 current and v11 as superseded record v1", () => {
    expect(snapshotLabel(12, 12)).toBe("v12 · v1.1 (current)");
    expect(snapshotLabel(11, 12)).toBe("v11 · record v1 (category from A), superseded by v1.1");
    expect(snapshotLabel(7, 12)).toBe("v7 · history");
  });
});

describe("Map layout for bundles v1.1", () => {
  it("keeps A's dimensions level with A and C1's apart when category comes from C1", async () => {
    const { categoryFromC1, geometry } = await import("@/features/monastery/data/map");
    const v11 = [
      { from: "A", to: "category" },
      { from: "C1", to: "subcategory" },
    ];
    const v12 = [
      { from: "C1", to: "category" },
      { from: "A", to: "language" },
    ];
    expect(categoryFromC1(v11)).toBe(false);
    expect(categoryFromC1(v12)).toBe(true);
    const old = geometry(1200, v11);
    const now = geometry(1200, v12);
    expect(old.nodes.category.y).toBe(old.nodes.A.y); // record v1: A → category on one line
    expect(now.nodes.language.y).toBe(now.nodes.A.y);
    expect(now.nodes.category.y).toBeGreaterThan(now.nodes.A.y);
    expect(now.height).toBeGreaterThan(old.height);
  });
});
