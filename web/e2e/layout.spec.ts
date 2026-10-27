import { expect, test } from "@playwright/test";

import { createResume, deleteResume, expectSaved, getResume } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E layout ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

test("reorder and hide sections, and the PDF follows (T4.5)", async ({ page, request }) => {
  await page.goto(`/resumes/${id}`);
  await page.getByRole("tab", { name: "Layout" }).click();
  const list = page.getByRole("list", { name: "Section order" });
  const names = () =>
    list
      .locator("[data-section]")
      .evaluateAll((els) => els.map((el) => el.getAttribute("data-section")));
  expect(await names()).toEqual([
    "education",
    "internships",
    "projects",
    "skills",
    "positions",
    "achievements",
    "interests",
  ]);

  // Drag Projects onto Education, then move Skills up with the keyboard-friendly button.
  await list
    .locator('[data-section="projects"]')
    .dragTo(list.locator('[data-section="education"]'));
  await page.getByRole("button", { name: "Move Skills up" }).click();
  await page.getByRole("button", { name: "Hide Interests" }).click();
  await page.getByRole("button", { name: "Hide Summary" }).click();

  expect(await names()).toEqual([
    "projects",
    "education",
    "skills",
    "internships",
    "positions",
    "achievements",
    "interests",
  ]);
  await expect(page.getByRole("button", { name: "Show Interests" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await expectSaved(page);
  const saved = await getResume(request, id);
  expect(saved.data.layout.order.slice(0, 3)).toEqual(["projects", "education", "skills"]);
  expect(new Set(saved.data.layout.hidden)).toEqual(new Set(["interests", "summary"]));
  expect(saved.data.interests.length).toBeGreaterThan(0); // hidden, not deleted

  const tex = await (await request.get(`/api/v1/resumes/${id}/tex`)).text();
  const at = (heading: string) => tex.indexOf(`\\section{${heading}}`);
  expect(at("Projects")).toBeGreaterThan(-1);
  expect(at("Projects")).toBeLessThan(at("Education"));
  expect(at("Education")).toBeLessThan(at("Technical Skills"));
  expect(at("Areas of Interest")).toBe(-1);
});
