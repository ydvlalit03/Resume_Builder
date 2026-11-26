import { expect, test } from "@playwright/test";

import { createResume, deleteResume } from "./helpers";

let resumeId: string;
let resumeTitle: string;

test.beforeEach(async ({ request }) => {
  resumeTitle = `E2E jobs ${Date.now()}`;
  resumeId = await createResume(request, resumeTitle);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, resumeId);
});

const STRIPE_ID = "aaaaaaaa-0000-4000-8000-000000000001";

const job = (over: Record<string, unknown>) => ({
  source: "greenhouse",
  url: "https://boards.greenhouse.io/acme/jobs/1",
  location: "Bengaluru, India",
  work_mode: "onsite",
  level: "unspecified",
  yc: false,
  team: "Engineering",
  employment: null,
  posted_at: new Date(Date.now() - 2 * 86_400_000).toISOString(),
  first_seen_at: new Date().toISOString(),
  closed_at: null,
  description_is_snippet: false,
  ...over,
});

const JOBS = [
  job({
    id: STRIPE_ID,
    company: "Stripe",
    title: "Software Engineer, New Grad",
    level: "entry",
    yc: true,
  }),
  job({
    id: "aaaaaaaa-0000-4000-8000-000000000002",
    company: "Rubrik",
    title: "Software Engineer Intern",
    level: "intern",
  }),
];
const RUN = {
  id: "bbbbbbbb-0000-4000-8000-000000000001",
  trigger: "schedule",
  started_at: new Date().toISOString(),
  finished_at: new Date().toISOString(),
  sources: ["greenhouse", "lever"],
  found: 227,
  new: 3,
  closed: 1,
  failures: ["lever/gone: not found: check the board token"],
};

test("browse jobs, save one, and open one in Job match (T5.6)", async ({ page }) => {
  const listQueries: URLSearchParams[] = [];
  let saved: Record<string, unknown> | null = null;
  await page.route("**/api/v1/jobs?*", async (route) => {
    const query = new URL(route.request().url()).searchParams;
    listQueries.push(query);
    const items = query.get("remote") === "true" ? [] : JOBS;
    await route.fulfill({ json: { total: items.length, items, last_run: RUN } });
  });
  await page.route("**/api/v1/jobs/aaaaaaaa-0000-4000-8000-000000000001", (route) =>
    route.fulfill({
      json: { ...JOBS[0], description: "Build payments APIs in Python. ".repeat(4) },
    }),
  );
  await page.route("**/api/v1/applications", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    saved = route.request().postDataJSON();
    await route.fulfill({ status: 201, json: { id: "x", ...saved } });
  });

  await page.goto("/");
  await page.getByRole("link", { name: "Jobs" }).click();
  await expect(page).toHaveURL("/jobs");

  const list = page.getByRole("list", { name: "Jobs" });
  await expect(list.getByRole("listitem")).toHaveCount(2);
  const stripe = list.getByRole("listitem", { name: "Stripe: Software Engineer, New Grad" });
  await expect(stripe).toContainText("YC");
  await expect(stripe).toContainText("Entry level");
  await expect(stripe).toContainText("posted 2 days ago");
  await expect(page.getByTestId("jobs-status")).toContainText("1 board(s) failed");
  // Senior roles are hidden unless asked for.
  expect(listQueries[0].getAll("level")).toEqual(["intern", "entry", "unspecified"]);

  await page.getByText("Remote only").click();
  await expect(page.getByText("No jobs match these filters.")).toBeVisible();
  await page.getByText("Remote only").click();

  await stripe.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved Stripe: Software Engineer, New Grad")).toBeVisible();
  expect(saved).toMatchObject({
    company: "Stripe",
    title: "Software Engineer, New Grad",
    stage: "saved",
    source: "Greenhouse",
    job_id: STRIPE_ID,
  });

  await stripe.getByLabel(/Resume to match with Stripe/).selectOption({ label: resumeTitle });
  await stripe.getByRole("button", { name: "Match" }).click();
  await expect(page).toHaveURL(`/resumes/${resumeId}?tab=match`);
  await expect(page.getByLabel("Job description")).toHaveValue(/Build payments APIs in Python/);
});
