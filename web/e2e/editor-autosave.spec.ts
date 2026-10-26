import { expect, test } from "@playwright/test";

import { createResume, deleteResume, expectSaved, getResume, saveStatus } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E editor ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

test("typed data survives a reload (T2.3)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  const location = page.getByLabel("Location");
  await location.fill("Delhi, India");
  await expect(saveStatus(page)).toHaveAttribute("data-save-status", "pending");
  await expectSaved(page);

  await page.reload();
  await expect(page.getByLabel("Location")).toHaveValue("Delhi, India");
});

test("a second tab editing a stale version gets a clear 409 (T2.3)", async ({ page, context }) => {
  await page.goto(`/resumes/${id}`);
  const other = await context.newPage();
  await other.goto(`/resumes/${id}`);
  await expect(other.getByLabel("Location")).toHaveValue("Roorkee, India");

  await page.getByLabel("Location").fill("Saved by tab one");
  await expectSaved(page);

  await other.getByLabel("Location").fill("Edited in tab two");
  await expect(saveStatus(other)).toHaveAttribute("data-save-status", "conflict", {
    timeout: 10_000,
  });
  await expect(other.getByText("This resume was changed in another tab or window")).toBeVisible();

  // The first tab's save stands.
  expect((await getResume(page.request, id)).data.basics.location).toBe("Saved by tab one");

  await other.getByRole("button", { name: "Reload latest" }).click();
  await expect(other.getByLabel("Location")).toHaveValue("Saved by tab one");
  await expectSaved(other);
});

test("server validation errors land on the field and block the save (T2.3)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  await page.getByLabel("Email").fill("not-an-email");
  await expect(saveStatus(page)).toHaveAttribute("data-save-status", "invalid", {
    timeout: 10_000,
  });
  await expect(page.getByText("Fix these to save")).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveAttribute("aria-invalid", "true");

  await page.getByLabel("Email").fill("lalit@iitr.ac.in");
  await expectSaved(page);
  await expect(page.getByText("Fix these to save")).toHaveCount(0);
  expect((await getResume(page.request, id)).data.basics.email).toBe("lalit@iitr.ac.in");
});

test("add, fill and reorder projects and bullets (T2.3)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  await page.getByRole("tab", { name: "Projects" }).click();
  await page.getByRole("button", { name: "Add project" }).click();

  const panel = page.getByRole("tabpanel");
  const titles = panel.getByLabel("Title");
  const last = (await titles.count()) - 1;
  await titles.nth(last).fill("Campus Mess Tracker");
  await panel.getByLabel("Tech stack").nth(last).fill("Next.js, FastAPI, Postgres");
  await panel.getByRole("button", { name: "Add bullet" }).nth(last).click();
  await panel
    .getByRole("textbox", { name: "Bullet 1", exact: true })
    .last()
    .fill("Built a menu and rating app for 2,000 students");
  await expectSaved(page);

  await panel.getByRole("button", { name: "Move Campus Mess Tracker up" }).click();
  await expectSaved(page);

  const saved = (await getResume(page.request, id)).data;
  const moved = saved.projects[saved.projects.length - 2];
  expect(moved.title).toBe("Campus Mess Tracker");
  expect(moved.stack).toEqual(["Next.js", "FastAPI", "Postgres"]);
  expect(moved.bullets[0].text).toBe("Built a menu and rating app for 2,000 students");
  expect(moved.bullets[0].id).toMatch(/^b_/);
});
