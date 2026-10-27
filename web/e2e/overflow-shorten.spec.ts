import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { deleteResume, expectSaved, getResume } from "./helpers";

/**
 * Overflow -> Shorten with AI -> one page (T4.1), against the real compiler. Only the model
 * is replaced (at /api/v1/ai/shorten), so the page count is real.
 */

const FIXTURE = path.join(__dirname, "..", "..", "backend", "tests", "fixtures", "lalit.json");
const LONG =
  "Built a streaming retrieval pipeline that indexes live match commentary, player statistics " +
  "and fan questions, re-ranks passages with a cross-encoder, caches hot answers and streams " +
  "partial responses so the chatbot stays responsive during peak traffic across every " +
  "tournament weekend";

let id: string;

test.beforeEach(async ({ request }) => {
  // lalit.json + 14 one-line bullets + 3 very long ones = 2 pages (measured with jake_ats).
  const data = JSON.parse(readFileSync(FIXTURE, "utf-8"));
  for (let k = 0; k < 14; k++) {
    data.positions[0].bullets.push({
      id: `b_fill_${k}`,
      text: `Ran weekly Git and Python workshops for club members, session ${k + 1}.`,
      hidden: false,
      source: "manual",
    });
  }
  for (let k = 0; k < 3; k++) {
    data.projects[0].bullets.push({
      id: `b_long_${k}`,
      text: `${LONG}, phase ${k + 1}.`,
      hidden: false,
      source: "manual",
    });
  }
  const res = await request.post("/api/v1/resumes", {
    data: { title: `E2E overflow ${Date.now()}`, role_label: "ML", template_id: "jake_ats", data },
  });
  expect(res.status()).toBe(201);
  id = (await res.json()).id;
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

test("an overflowing resume is shortened to one page with AI (T4.1)", async ({ page, request }) => {
  const asked: string[][] = [];
  await page.route("**/api/v1/ai/shorten", async (route) => {
    const body = route.request().postDataJSON() as { bullet_ids: string[] };
    asked.push(body.bullet_ids);
    await route.fulfill({
      json: {
        generation_id: "33333333-3333-4333-8333-333333333333",
        bullets: body.bullet_ids.map((bulletId, i) => ({
          bullet_id: bulletId,
          original: `${LONG}, phase ${i + 1}.`,
          proposal: {
            text: `Built a cached, streaming retrieval pipeline for live matches (phase ${i + 1}).`,
            placeholders: [],
            violations_fixed: [],
            warnings: [],
          },
        })),
        unchanged: [],
      },
    });
  });
  await page.route("**/api/v1/ai/events", (route) => route.fulfill({ status: 204 }));

  await page.goto(`/resumes/${id}`);
  const banner = page.getByRole("alert").filter({ hasText: "Over one page" });
  await expect(banner).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("2 pages")).toBeVisible();
  await expect(banner.getByRole("listitem")).toHaveCount(3);

  await banner.getByRole("button", { name: "Shorten with AI" }).click();
  await expect(banner.locator("[data-shorten]")).toHaveCount(3);
  expect(asked).toEqual([["b_long_0", "b_long_1", "b_long_2"]]);
  await expect(banner.getByText("chars").first()).toBeVisible();

  await banner.getByRole("button", { name: "Accept all" }).click();

  await expectSaved(page);
  await expect(page.getByText("1 page", { exact: true })).toBeVisible({ timeout: 20_000 });
  await expect(banner).toHaveCount(0);
  const saved = await getResume(request, id);
  const texts = saved.data.projects[0].bullets.map((b: { text: string }) => b.text);
  expect(texts).toContain(
    "Built a cached, streaming retrieval pipeline for live matches (phase 1).",
  );
});
