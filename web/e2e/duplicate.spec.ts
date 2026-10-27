import { expect, test } from "@playwright/test";

import { createResume, deleteResume, expectSaved, getResume } from "./helpers";

let ids: string[] = [];

test.afterEach(async ({ request }) => {
  for (const id of ids) await deleteResume(request, id);
  ids = [];
});

test("duplicate a version, edit the copy, and the original is unchanged (T4.2)", async ({
  page,
  request,
}) => {
  const title = `E2E ML ${Date.now()}`;
  const sourceId = await createResume(request, title);
  ids.push(sourceId);
  const before = await getResume(request, sourceId);

  await page.goto("/");
  const row = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: title }) });
  await row.getByRole("button", { name: `Duplicate ${title}` }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Title").fill(`${title} DA`);
  await dialog.getByLabel("Role").fill("Data Analyst");
  await dialog.getByRole("button", { name: "Duplicate" }).click();

  // Lands in the copy's editor.
  await expect(page).toHaveURL(/\/resumes\/[0-9a-f-]{36}$/);
  const copyId = page.url().split("/").pop()!;
  ids.push(copyId);
  expect(copyId).not.toBe(sourceId);
  await expect(page.getByRole("heading", { name: `${title} DA` })).toBeVisible();

  await page.getByLabel("Location").fill("Mumbai, India");
  await expectSaved(page);

  const copy = await getResume(request, copyId);
  expect(copy.data.basics.location).toBe("Mumbai, India");
  expect(copy.duplicated_from).toBe(sourceId);
  const after = await getResume(request, sourceId);
  expect(after.data).toEqual(before.data);
  expect(after.version).toBe(before.version);

  await page.goto("/");
  await expect(page.getByText(`copy of ${title}`)).toBeVisible();
});
