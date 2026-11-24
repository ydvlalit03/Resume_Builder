import { expect, test, type APIRequestContext } from "@playwright/test";

import { createResume, deleteResume } from "./helpers";

let resumeId: string;
const created: string[] = [];

test.beforeEach(async ({ request }) => {
  resumeId = await createResume(request, `E2E tracker ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  for (const id of created.splice(0)) await request.delete(`/api/v1/applications/${id}`);
  await deleteResume(request, resumeId);
});

async function cardsIn(request: APIRequestContext, company: string) {
  const all = (await (await request.get("/api/v1/applications")).json()) as {
    id: string;
    company: string;
    stage: string;
  }[];
  return all.filter((a) => a.company === company);
}

test("add, drag, move and review an application on the board (T5.7)", async ({ page, request }) => {
  const company = `Acme ${Date.now()}`;
  await page.goto("/");
  await page.getByRole("link", { name: "Applications" }).click();
  await expect(page).toHaveURL("/applications");

  await page.getByRole("button", { name: "Add application" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Company").fill(company);
  await dialog.getByLabel("Role").fill("ML Intern");
  await dialog.getByLabel("Resume version sent").selectOption(resumeId);
  await dialog.getByLabel("Applied on").fill("2026-11-10");
  await dialog.getByLabel("Source").fill("LinkedIn");
  await dialog.getByRole("button", { name: "Add" }).click();
  await expect(dialog).toBeHidden();

  const column = (name: string) => page.getByRole("region", { name });
  const card = page.locator("article", { hasText: company });
  await expect(column("Applied").locator("article", { hasText: company })).toBeVisible();
  await expect(card).toContainText("E2E tracker");
  await expect(card).toContainText("LinkedIn");
  const [saved] = await cardsIn(request, company);
  created.push(saved.id);
  await expect(page.getByTestId("response-rate")).toContainText("Baseline");

  // Drag to "Online test".
  await card.dragTo(column("Online test"));
  await expect(column("Online test").locator("article", { hasText: company })).toBeVisible();
  await expect.poll(async () => (await cardsIn(request, company))[0].stage).toBe("oa");

  // Keyboard-friendly path: the stage menu on the card.
  await card.getByLabel(`Stage for ${company}`).selectOption("interview");
  await expect(column("Interview").locator("article", { hasText: company })).toBeVisible();
  await expect.poll(async () => (await cardsIn(request, company))[0].stage).toBe("interview");

  // History in the edit dialog, then delete.
  await card.getByRole("button", { name: new RegExp(company) }).click();
  const history = page.getByRole("list", { name: "Stage history" });
  await expect(history.getByRole("listitem")).toHaveText([
    /Added as Applied/,
    /Applied → Online test/,
    /Online test → Interview/,
  ]);
  await expect(page.getByLabel("Applied on")).toHaveValue("2026-11-10");
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(card).toHaveCount(0);
  expect(await cardsIn(request, company)).toEqual([]);
  created.splice(0);
});

test("a failed move snaps the card back (T5.7)", async ({ page, request }) => {
  const company = `Rollback ${Date.now()}`;
  const res = await request.post("/api/v1/applications", {
    data: { company, title: "SDE Intern" },
  });
  created.push((await res.json()).id);
  await page.route("**/api/v1/applications/*", (route) =>
    route.request().method() === "PATCH"
      ? route.fulfill({
          status: 503,
          json: { type: "x", title: "Down", status: 503, detail: "Server busy" },
        })
      : route.fallback(),
  );

  await page.goto("/applications");
  const card = page.locator("article", { hasText: company });
  await card.getByLabel(`Stage for ${company}`).selectOption("offer");

  await expect(page.getByText("Server busy")).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Applied" }).locator("article", { hasText: company }),
  ).toBeVisible();
});
