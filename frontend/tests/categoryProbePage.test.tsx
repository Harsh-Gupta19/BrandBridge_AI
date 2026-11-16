import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CategoryProbePage } from "@/pages/dashboard/dev/CategoryProbePage";
import { mlProbeService } from "@/services/MlProbes/mlProbeService";
import type { CategoryProbeResponse } from "@/services/MlProbes/types";

const result: CategoryProbeResponse = {
  embedded_text: "Aaj ka masala dosa recipe homecooking",
  index_size: 1657,
  by_centroid: [
    { category: "food", score: 0.885 },
    { category: "music", score: 0.88 },
  ],
  by_vote: [
    { category: "food", score: 0.67 },
    { category: "lifestyle", score: 0.1 },
  ],
  neighbours: [
    {
      creator_id: "11111111-1111-1111-1111-111111111111",
      display_name: "Zayka Ka Tadka",
      categories: ["food"],
      similarity: 0.877,
    },
  ],
};

function renderPage() {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <CategoryProbePage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("CategoryProbePage", () => {
  it("asks for some text before analysing", async () => {
    const probe = vi.spyOn(mlProbeService, "categoryProbe");
    renderPage();

    await userEvent.click(screen.getByRole("button", { name: "Analyse" }));

    expect(await screen.findByText("Write at least 3 characters")).toBeInTheDocument();
    expect(probe).not.toHaveBeenCalled();
  });

  it("shows the categories, the nearest creators and what the model read", async () => {
    const probe = vi
      .spyOn(mlProbeService, "categoryProbe")
      .mockResolvedValue({ data: result, status: 200 } as AxiosResponse<CategoryProbeResponse>);
    renderPage();

    await userEvent.type(screen.getByLabelText("Bio or post"), "Aaj ka masala dosa recipe 🔥");
    await userEvent.click(screen.getByRole("button", { name: "Analyse" }));

    expect(await screen.findByText("Aaj ka masala dosa recipe homecooking")).toBeInTheDocument();
    expect(screen.getAllByText("food").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("67%")).toBeInTheDocument();
    expect(screen.getByText("0.885")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Zayka Ka Tadka" })).toHaveAttribute(
      "href",
      "/dashboard/creators/11111111-1111-1111-1111-111111111111",
    );
    expect(screen.getByText("Compared with 1657 creators.")).toBeInTheDocument();
    expect(probe).toHaveBeenCalledWith(expect.any(AbortSignal), {
      text: "Aaj ka masala dosa recipe 🔥",
      neighbours: 15,
    });
  });
});
