import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { projectAssistantService } from "@/services/ProjectAssistant/projectAssistantService";

import { ProjectAssistant } from "./ProjectAssistant";

vi.mock("@/services/ProjectAssistant/projectAssistantService", () => ({
  projectAssistantService: { meta: vi.fn(), ask: vi.fn() },
}));

const meta = {
  enabled: true,
  title: "Ask about BrandBridge AI",
  intro: "Ask me anything about the project.",
  suggestions: ["How does the two-sided matching model work?"],
  report_url: null,
};

describe("ProjectAssistant", () => {
  beforeEach(() => {
    vi.mocked(projectAssistantService.meta).mockResolvedValue({ data: meta } as never);
  });

  it("opens the panel and shows suggested questions", async () => {
    render(<ProjectAssistant />);
    await userEvent.click(screen.getByRole("button", { name: /ask about this project/i }));
    expect(await screen.findByText(meta.suggestions[0])).toBeInTheDocument();
  });

  it("asks a suggested question and shows the answer with a report source", async () => {
    vi.mocked(projectAssistantService.ask).mockResolvedValue({
      data: {
        status: "ANSWERED",
        answer: "Each pair is scored from both sides.\n- Sb for the brand\n- Sc for the creator",
        fallback: "none",
        language: "en",
        citations: [
          {
            title: "BrandBridge AI — Final project report",
            section_title: "11.1 The idea in one picture",
            page_from: 53,
            page_to: 53,
            source: "report",
            snippet: "…",
          },
        ],
        cache_hit: false,
        latency_ms: 1200,
      },
    } as never);
    render(<ProjectAssistant />);
    await userEvent.click(screen.getByRole("button", { name: /ask about this project/i }));
    await userEvent.click(await screen.findByText(meta.suggestions[0]));
    expect(await screen.findByText("Sb for the brand")).toBeInTheDocument();
    expect(screen.getByText(/Report · p\. 53/)).toBeInTheDocument();
  });

  it("reveals the answer word by word, then shows its sources", async () => {
    const matchMedia = vi.fn().mockReturnValue({ matches: false });
    vi.stubGlobal("matchMedia", matchMedia);
    vi.mocked(projectAssistantService.ask).mockResolvedValue({
      data: {
        status: "ANSWERED",
        answer: "The live site runs on Azure App Service with a Supabase database.",
        fallback: "none",
        language: "en",
        citations: [
          {
            title: "BrandBridge AI — Final project report",
            section_title: "15.4 Deployment",
            page_from: 72,
            page_to: 72,
            source: "report",
            snippet: "…",
          },
        ],
        cache_hit: false,
        latency_ms: 900,
      },
    } as never);
    render(<ProjectAssistant />);
    await userEvent.click(screen.getByRole("button", { name: /ask about this project/i }));
    await userEvent.click(await screen.findByText(meta.suggestions[0]));
    // Sources wait until the whole answer has been shown.
    expect(await screen.findByText(/The live site/)).toBeInTheDocument();
    expect(screen.queryByText(/Report · p\. 72/)).not.toBeInTheDocument();
    expect(await screen.findByText(/Report · p\. 72/)).toBeInTheDocument();
    expect(screen.getByText(/Supabase database\.$/)).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("says plainly when the documents do not cover the question and offers suggestions", async () => {
    vi.mocked(projectAssistantService.ask).mockResolvedValue({
      data: {
        status: "NOT_COVERED",
        answer: "I couldn't find this in the project report right now.",
        fallback: "extractive",
        language: "en",
        citations: [],
        cache_hit: false,
        latency_ms: 300,
      },
    } as never);
    render(<ProjectAssistant />);
    await userEvent.click(screen.getByRole("button", { name: /ask about this project/i }));
    await userEvent.click(await screen.findByText(meta.suggestions[0]));
    expect(
      await screen.findByText(/couldn't find that in the project report or FAQ/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Try rephrasing with specific words/i)).toBeInTheDocument();
    // The generic server wording is not shown; the suggestions can be asked with one click.
    expect(screen.queryByText(/report right now/i)).not.toBeInTheDocument();
    expect(screen.getAllByText(meta.suggestions[0]).length).toBeGreaterThan(0);
  });

  it("explains a failed request and retries the same question", async () => {
    vi.mocked(projectAssistantService.ask).mockReset();
    vi.mocked(projectAssistantService.ask)
      .mockRejectedValueOnce({ isAxiosError: true, message: "Network Error" })
      .mockResolvedValueOnce({
        data: {
          status: "ANSWERED",
          answer: "Each pair is scored from both sides.",
          fallback: "none",
          language: "en",
          citations: [],
          cache_hit: false,
          latency_ms: 500,
        },
      } as never);
    render(<ProjectAssistant />);
    await userEvent.click(screen.getByRole("button", { name: /ask about this project/i }));
    await userEvent.click(await screen.findByText(meta.suggestions[0]));
    expect(await screen.findByText(/can't reach the assistant right now/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText(/scored from both sides/i)).toBeInTheDocument();
    expect(projectAssistantService.ask).toHaveBeenCalledTimes(2);
  });

  it("hides itself when the server says the feature is off (404)", async () => {
    vi.mocked(projectAssistantService.meta).mockRejectedValue({
      isAxiosError: true,
      response: { status: 404 },
    });
    const { container } = render(<ProjectAssistant />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
