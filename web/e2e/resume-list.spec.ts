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

  const row = page.getByRole("listitem").filter({ hasText: title });
  await expect(row).toBeVisible();

  await row.getByRole("button", { name: `Delete ${title}` }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();
  await expect(row).toHaveCount(0);

  expect(await page.evaluate(() => (window as unknown as { __noReload?: boolean }).__noReload)).toBe(
    true,
  );
});
