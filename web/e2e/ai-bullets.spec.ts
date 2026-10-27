import { expect, test, type Page } from "@playwright/test";

import { createResume, deleteResume, expectSaved, getResume } from "./helpers";

/**
 * The AI panel end to end (T3.8). The model is replaced at the network edge (/api/v1/ai/*),
 * so this runs without an API key; saving goes through the real backend.
 */

let id: string;
const GENERATION = "11111111-1111-4111-8111-111111111111";
const TRANSFORMED = "22222222-2222-4222-8222-222222222222";

const proposal = (text: string, extra: Record<string, unknown> = {}) => ({
  text,
  placeholders: [...text.matchAll(/\[X%?\]/g)].map((m) => ({
    start: m.index,
    end: m.index + m[0].length,
  })),
  violations_fixed: [],
  warnings: [],
  ...extra,
});

const BULLETS = [
  "Cut answer latency by [X%] by streaming match updates through Pathway.",
  "Designed a LangChain retrieval chain that answers live sports questions.",
  "Built a FastAPI service exposing the RAG chatbot to 200+ concurrent users.",
];

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E AI ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

async function mockAi(page: Page) {
  const events: Record<string, unknown>[] = [];
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/v1/ai/bullets", async (route) => {
    requests.push(route.request().postDataJSON());
    await route.fulfill({
      json: {
        generation_id: GENERATION,
        bullets: [
          proposal(BULLETS[0], {
            violations_fixed: [{ kind: "number", term: "45%", action: "replaced" }],
          }),
          proposal(BULLETS[1]),
          proposal(BULLETS[2], { warnings: ["too_long"] }),
        ],
      },
    });
  });
  await page.route("**/api/v1/ai/bullets/transform", async (route) => {
    requests.push(route.request().postDataJSON());
    await route.fulfill({
      json: { generation_id: TRANSFORMED, bullet: proposal("Built a LangChain sports Q&A bot.") },
    });
  });
  await page.route("**/api/v1/ai/events", async (route) => {
    events.push(route.request().postDataJSON());
    await route.fulfill({ status: 204 });
  });
  return { events, requests };
}

async function openAiForFirstProject(page: Page) {
  await page.goto(`/resumes/${id}`);
  await page.getByRole("tab", { name: "Projects" }).click();
  await page.getByRole("button", { name: "Write with AI" }).first().click();
  return page.getByRole("region", { name: "AI bullets" });
}

test("generate, accept, edit, shorten and discard AI bullets (T3.8)", async ({ page, request }) => {
  const { events, requests } = await mockAi(page);
  const panel = await openAiForFirstProject(page);

  // The project has a repo, so the GitHub input is preselected with its URL.
  await expect(panel.getByRole("radio", { name: "GitHub repo" })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await expect(panel.getByLabel("Repository URL")).toHaveValue(
    "https://github.com/ydvlalit03/pathway-rag",
  );
  await panel.getByRole("radio", { name: "Describe it" }).click();
  await panel
    .getByLabel("What did you do?")
    .fill("Built a RAG chatbot for sports queries using LangChain and Pathway");
  await panel.getByRole("button", { name: "Write 3 bullets" }).click();

  const cards = panel.locator("[data-proposal]");
  await expect(cards).toHaveCount(3);
  expect(requests[0]).toMatchObject({
    resume_id: id,
    item_id: "prj_1",
    input: {
      type: "text",
      text: "Built a RAG chatbot for sports queries using LangChain and Pathway",
    },
  });
  // Placeholders are highlighted; fact-check fixes and warnings are shown.
  await expect(cards.nth(0).locator("mark")).toHaveText("[X%]");
  await expect(cards.nth(0)).toContainText("45% → placeholder");
  await expect(cards.nth(2)).toContainText("Longer than one line");

  // Accept the first as-is.
  await cards.nth(0).getByRole("button", { name: "Accept" }).click();
  await expect(cards).toHaveCount(2);

  // Shorten the (new) first card: it is replaced in place by the transformed bullet.
  await cards.nth(0).getByRole("button", { name: "Shorter" }).click();
  await expect(cards.nth(0)).toContainText("Built a LangChain sports Q&A bot.");
  expect(requests[1]).toMatchObject({
    generation_id: GENERATION,
    item_id: "prj_1",
    bullet_text: BULLETS[1],
    action: "shorter",
  });

  // Edit the last one, then accept the edit.
  await cards.nth(1).getByRole("button", { name: "Edit" }).click();
  await cards.nth(1).getByLabel("Edit proposal").fill("Built a FastAPI service for the RAG bot.");
  await cards.nth(1).getByRole("button", { name: "Accept edit" }).click();

  // Discard the shortened one.
  await cards.nth(0).getByRole("button", { name: "Discard" }).click();
  await expect(cards).toHaveCount(0);

  // Accepted bullets were saved through the normal PUT, marked as AI.
  await expectSaved(page);
  const saved = await getResume(request, id);
  const bullets = saved.data.projects[0].bullets;
  expect(bullets.slice(-2)).toMatchObject([
    { text: BULLETS[0], source: "ai", hidden: false },
    { text: "Built a FastAPI service for the RAG bot.", source: "ai" },
  ]);

  await expect.poll(() => events.length).toBe(3);
  expect(events).toEqual([
    { generation_id: GENERATION, bullet_index: 0, action: "accepted", final_text: BULLETS[0] },
    {
      generation_id: GENERATION,
      bullet_index: 2,
      action: "edited",
      final_text: "Built a FastAPI service for the RAG bot.",
    },
    { generation_id: TRANSFORMED, bullet_index: 0, action: "discarded", final_text: null },
  ]);
});

test("regenerate records the rejected bullet (T3.8)", async ({ page }) => {
  const { events } = await mockAi(page);
  const panel = await openAiForFirstProject(page);
  await panel.getByRole("radio", { name: "Describe it" }).click();
  await panel.getByLabel("What did you do?").fill("Built a RAG chatbot with LangChain");
  await panel.getByRole("button", { name: "Write 3 bullets" }).click();

  await panel.locator("[data-proposal]").nth(1).getByRole("button", { name: "Regenerate" }).click();

  await expect(panel.locator("[data-proposal]").nth(1)).toContainText("Built a LangChain sports");
  await expect.poll(() => events.length).toBe(1);
  expect(events[0]).toMatchObject({
    generation_id: GENERATION,
    bullet_index: 1,
    action: "regenerated",
  });
});

test("an AI error is shown in the panel (T3.8)", async ({ page }) => {
  await page.route("**/api/v1/ai/bullets", (route) =>
    route.fulfill({
      status: 429,
      json: {
        type: "ai_daily_cap",
        title: "Daily AI Limit Reached",
        status: 429,
        detail: "Daily AI limit of 200 calls reached. It resets at 00:00 UTC.",
      },
    }),
  );
  const panel = await openAiForFirstProject(page);
  await panel.getByRole("button", { name: "Write 3 bullets" }).click();

  await expect(panel.getByRole("alert")).toHaveText(
    "Daily AI limit of 200 calls reached. It resets at 00:00 UTC.",
  );
});

test("Export warns when [X%] placeholders remain (T3.8)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  await page.getByRole("tab", { name: "Projects" }).click();
  // The fixture's internship already has one "[X%]" bullet; add a second one here.
  await page.getByRole("button", { name: "Add bullet" }).first().click();
  const bullet = page.getByRole("textbox", { name: /^Bullet \d+$/ }).last();
  await bullet.fill("Cut cloud costs by [X%] with spot instances.");
  await expect(page.getByText("Replace [X%] / [X] with your real number").first()).toBeVisible();

  await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export PDF" }).click(),
  ]);

  await expect(page.getByText("2 bullets still have [X%] placeholders")).toBeVisible();
});
