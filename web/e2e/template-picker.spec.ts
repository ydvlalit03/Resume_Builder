import { expect, test } from "@playwright/test";

import { createResume, deleteResume, expectSaved, getResume } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E templates ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

// The backend ships one template until T4.3, so a second one is mocked here: the test
// proves the UI flow (PATCH only the template id, keep the data, recompile at once).
const CAMPUS = {
  id: "campus_mock",
  name: "Campus (mock)",
  ats: "not_optimised",
  version: "0.0.1",
  max_bullet_chars: 90,
  thumbnail: null,
  description: "Two-column campus placement format.",
};

test("switching template patches only the template and keeps the data (T2.5)", async ({ page }) => {
  await page.route("**/api/v1/templates", async (route) => {
    const real = await (await route.fetch()).json();
    await route.fulfill({ json: [...real, CAMPUS] });
  });
  let patchBody: unknown = null;
  await page.route(`**/api/v1/resumes/${id}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    patchBody = route.request().postDataJSON();
    const current = await getResume(page.request, id);
    await route.fulfill({ json: { ...current, template_id: CAMPUS.id } });
  });
  let compilesAfterSwitch = 0;
  await page.route("**/api/v1/resumes/*/compile", async (route) => {
    if (patchBody) compilesAfterSwitch++;
    await route.fallback();
  });

  await page.goto(`/resumes/${id}`);
  await page.getByLabel("Location").fill("Kept across templates");
  await expectSaved(page);

  await page.getByRole("button", { name: /Jake's Resume/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("radio", { name: /Jake's Resume/ })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await expect(dialog.getByText("ATS safe")).toBeVisible();
  await expect(dialog.getByText("Not optimised for ATS")).toBeVisible();

  await dialog.getByRole("radio", { name: /Campus \(mock\)/ }).click();
  await expect(dialog).toBeHidden();

  expect(patchBody).toEqual({ template_id: CAMPUS.id });
  await expect(page.getByRole("button", { name: /Campus \(mock\)/ })).toBeVisible();
  await expect(page.getByLabel("Location")).toHaveValue("Kept across templates");
  await expect.poll(() => compilesAfterSwitch, { timeout: 1500 }).toBeGreaterThan(0);

  // The new template's line limit drives the bullet counters.
  await page.getByRole("tab", { name: "Projects" }).click();
  await expect(page.getByText(/\/ 90$/).first()).toBeVisible();
});
