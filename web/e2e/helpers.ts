import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, type APIRequestContext, type Page } from "@playwright/test";

const FIXTURE = path.join(__dirname, "..", "..", "backend", "tests", "fixtures", "lalit.json");

/** A fresh resume seeded with the backend's lalit.json fixture. */
export async function createResume(request: APIRequestContext, title: string): Promise<string> {
  const data = JSON.parse(readFileSync(FIXTURE, "utf-8"));
  const res = await request.post("/api/v1/resumes", {
    data: { title, role_label: "ML Engineer", template_id: "jake_ats", data },
  });
  expect(res.status()).toBe(201);
  return (await res.json()).id;
}

export async function deleteResume(request: APIRequestContext, id: string) {
  await request.delete(`/api/v1/resumes/${id}`);
}

export async function getResume(request: APIRequestContext, id: string) {
  const res = await request.get(`/api/v1/resumes/${id}`);
  expect(res.ok()).toBe(true);
  return res.json();
}

export function saveStatus(page: Page) {
  return page.locator("[data-save-status]");
}

export async function expectSaved(page: Page) {
  await expect(saveStatus(page)).toHaveAttribute("data-save-status", "saved", { timeout: 10_000 });
}
