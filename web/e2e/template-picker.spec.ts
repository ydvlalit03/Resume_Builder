import { expect, test } from "@playwright/test";

import { createResume, deleteResume, expectSaved, getResume } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E templates ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

test("switching template patches only the template and keeps the data (T2.5, T4.3)", async ({
  page,
  request,
}) => {
  let patchBody: unknown = null;
  page.on("request", (req) => {
    if (req.method() === "PATCH" && req.url().endsWith(`/api/v1/resumes/${id}`)) {
      patchBody = req.postDataJSON();
    }
  });
  let compilesAfterSwitch = 0;
  await page.route("**/api/v1/resumes/*/compile", async (route) => {
    if (patchBody) compilesAfterSwitch++;
    await route.fallback();
  });

  await page.goto(`/resumes/${id}`);
  await page.getByLabel("Location").fill("Kept across templates");
  await expectSaved(page);
  const before = await getResume(request, id);

  await page.getByRole("button", { name: /Jake's Resume/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("radio", { name: /Jake's Resume/ })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  // Three real templates: two ATS-safe, one campus format that is not.
  await expect(dialog.getByRole("radio")).toHaveCount(3);
  await expect(dialog.getByText("ATS safe")).toHaveCount(2);
  await expect(dialog.getByRole("radio", { name: /Campus classic/ })).toContainText(
    "Not optimised for ATS",
  );

  await dialog.getByRole("radio", { name: /Campus classic/ }).click();
  await expect(dialog).toBeHidden();

  await expect.poll(() => patchBody).toEqual({ template_id: "campus_classic" });
  await expect(page.getByRole("button", { name: /Campus classic/ })).toBeVisible();
  await expect(page.getByLabel("Location")).toHaveValue("Kept across templates");
  await expect.poll(() => compilesAfterSwitch, { timeout: 3000 }).toBeGreaterThan(0);
  const after = await getResume(request, id);
  expect(after.template_id).toBe("campus_classic");
  expect(after.data).toEqual(before.data);

  // The new template's line limit (campus_classic: 110) drives the bullet counters.
  await page.getByRole("tab", { name: "Projects" }).click();
  await expect(page.getByText(/\/ 110$/).first()).toBeVisible();
});
