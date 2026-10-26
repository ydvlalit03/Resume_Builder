import { readFile } from "node:fs/promises";

import { expect, test, type Page } from "@playwright/test";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";

import { createResume, deleteResume } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E export ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

/** Click Export and return the download's name and its extracted text. */
async function exportPdf(page: Page) {
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export PDF" }).click(),
  ]);
  const bytes = await readFile(await download.path());
  expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");

  const pdf = await getDocument({ data: new Uint8Array(bytes) }).promise;
  let text = "";
  for (let i = 1; i <= pdf.numPages; i++) {
    const content = await (await pdf.getPage(i)).getTextContent();
    text += content.items.map((item) => ("str" in item ? item.str : "")).join(" ");
  }
  return { filename: download.suggestedFilename(), pages: pdf.numPages, text };
}

test("Export downloads Name_Role_Resume.pdf with selectable text (T2.6)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  const { filename, pages, text } = await exportPdf(page);
  expect(filename).toBe("Lalit_Yadav_ML_Engineer_Resume.pdf");
  expect(pages).toBe(1);
  expect(text).toContain("Lalit Yadav");
  expect(text).toContain("IIT Roorkee");
});

test("Export saves pending edits first (T2.6)", async ({ page }) => {
  await page.goto(`/resumes/${id}`);
  await page.getByLabel("Location").fill("Exported straight away");
  // No waiting for the 1 s autosave: Export must flush it.
  const { text } = await exportPdf(page);
  expect(text).toContain("Exported straight away");
});

test("a failed export shows a message instead of a broken download (T2.6)", async ({ page }) => {
  await page.route("**/api/v1/resumes/*/export", (route) =>
    route.fulfill({
      status: 504,
      json: { type: "compile_timeout", title: "Timed out", status: 504, detail: "10 s" },
    }),
  );
  await page.goto(`/resumes/${id}`);
  await page.getByRole("button", { name: "Export PDF" }).click();
  await expect(page.getByText("Compiling took too long")).toBeVisible();
});
