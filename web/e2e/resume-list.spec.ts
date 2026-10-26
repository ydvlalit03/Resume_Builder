import { expect, test } from "@playwright/test";

test("create and delete a resume without a page reload (T2.2)", async ({ page }) => {
  const title = `E2E list ${Date.now()}`;
  await page.goto("/");
  // Survives client-side updates, vanishes on a full reload.
  await page.evaluate(() => ((window as unknown as { __noReload: boolean }).__noReload = true));

  await page.getByRole("button", { name: "New resume" }).click();
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Role").fill("QA Engineer");
  await page.getByRole("button", { name: "Create" }).click();

  // Creating opens the editor (client-side navigation); go back to the list the same way.
  await expect(page).toHaveURL(/\/resumes\/[0-9a-f-]{36}$/);
  await page.getByRole("link", { name: "All resumes" }).click();
  await expect(page).toHaveURL("/");

  // Rows are the list items that link to an editor (toasts are list items too).
  const row = page.getByRole("listitem").filter({ has: page.getByRole("link", { name: title }) });
  await expect(row).toBeVisible();

  await row.getByRole("button", { name: `Delete ${title}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(row).toHaveCount(0);

  expect(
    await page.evaluate(() => (window as unknown as { __noReload?: boolean }).__noReload),
  ).toBe(true);
});
