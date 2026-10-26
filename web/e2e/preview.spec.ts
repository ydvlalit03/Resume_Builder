import { expect, test, type Page } from "@playwright/test";

import { createResume, deleteResume, expectSaved } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E preview ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

const preview = (page: Page) => page.getByTestId("pdf-preview");

async function shownPdfId(page: Page) {
  await expect(preview(page).locator("canvas").first()).toBeVisible({ timeout: 20_000 });
  return preview(page).getAttribute("data-pdf-id");
}

/** The pdf id the server has for the resume's current data (a cache hit, so cheap). */
async function latestPdfId(page: Page) {
  const res = await page.request.post(`/api/v1/resumes/${id}/compile`);
  expect(res.ok()).toBe(true);
  return (await res.json()).pdf_id as string;
}

test("an edit recompiles the preview after saving (T2.4)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  const first = await shownPdfId(page);

  await page.getByLabel("Location").fill("Pune, India");
  await expectSaved(page);
  await expect(preview(page)).not.toHaveAttribute("data-pdf-id", first!, { timeout: 15_000 });
  await expect(preview(page)).toHaveAttribute("data-pdf-id", await latestPdfId(page));
  await expect(preview(page).locator(".textLayer").first()).toContainText("Pune, India");
});

test("a slow older compile never replaces a newer preview (T2.4)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  await shownPdfId(page);

  // From now on, hold the FIRST compile response back for 4 s (its body is taken from the
  // server at request time, so it describes the older data).
  let calls = 0;
  await page.route("**/api/v1/resumes/*/compile", async (route) => {
    const n = ++calls;
    const response = await route.fetch();
    if (n === 1) await new Promise((r) => setTimeout(r, 4000));
    await route.fulfill({ response }).catch(() => {}); // aborted by the newer compile
  });

  const location = page.getByLabel("Location");
  await location.fill("Older edit");
  await expectSaved(page);
  await page.getByRole("button", { name: "Refresh" }).click(); // compile #1: slow

  await location.fill("Newer edit");
  await expectSaved(page);
  await page.getByRole("button", { name: "Refresh" }).click(); // compile #2: fast

  const newest = await latestPdfId(page);
  await expect(preview(page)).toHaveAttribute("data-pdf-id", newest, { timeout: 15_000 });
  // Outlast the slow response: the preview must still show the newest PDF.
  await page.waitForTimeout(5000);
  await expect(preview(page)).toHaveAttribute("data-pdf-id", newest);
  await expect(preview(page).locator(".textLayer").first()).toContainText("Newer edit");
  expect(calls).toBeGreaterThanOrEqual(2);
});

test("a compile failure is shown with its TeX log (T2.4)", async ({ page }) => {
  await page.route("**/api/v1/resumes/*/compile", (route) =>
    route.fulfill({
      status: 422,
      contentType: "application/json",
      body: JSON.stringify({
        type: "compile_failed",
        title: "PDF Compilation Failed",
        status: 422,
        detail: "tectonic exited with 1",
        log: "! Undefined control sequence.\nl.42 \\badmacro",
      }),
    }),
  );
  await page.goto(`/resumes/${id}`);
  await expect(page.getByText("The template could not typeset this resume")).toBeVisible();
  await page.getByText("TeX log", { exact: true }).click();
  await expect(page.getByText("! Undefined control sequence.")).toBeVisible();
});
