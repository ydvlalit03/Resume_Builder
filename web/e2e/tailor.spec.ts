import { expect, test } from "@playwright/test";

import { createResume, deleteResume } from "./helpers";

let id: string;
let tailoredId: string | null = null;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E tailor ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
  if (tailoredId) await deleteResume(request, tailoredId);
  tailoredId = null;
});

const JD =
  "Machine Learning Intern. Requirements: Python, PyTorch, retrieval-augmented generation. " +
  "Nice to have: Kubernetes.";

const edit = (over: Record<string, unknown>) => ({
  kind: "bullet",
  reason: "",
  skills_gained: [],
  skills_lost: [],
  violations_fixed: [],
  placeholders: [],
  warnings: [],
  ...over,
});

const PROPOSAL = {
  id: "11111111-1111-4111-8111-111111111111",
  base_version: 1,
  status: "pending",
  score_before: 60,
  score_after: 70,
  note: null,
  applied_resume_id: null,
  created_at: "2026-11-25T10:00:00Z",
  edits: [
    edit({
      edit_id: "e1",
      path: "projects[prj_1].bullets[b1].text",
      where: "Projects · RAG Chatbot",
      before: "Developed a streaming RAG service using Pathway.",
      after: "Developed a streaming retrieval-augmented generation service using Pathway.",
      reason: "The job asks for retrieval-augmented generation.",
    }),
    edit({
      edit_id: "e2",
      path: "internships[i1].bullets[b2].text",
      where: "Experience · ML Intern, Acme",
      before: "Built a retrieval pipeline over 50k papers.",
      after: "Built a retrieval pipeline over [X]k papers.",
      warnings: ["dropped_number"],
      violations_fixed: [{ kind: "number", term: "60", action: "replaced" }],
      placeholders: [[33, 36]],
    }),
    edit({
      edit_id: "e3",
      kind: "skills_order",
      path: "skills[sk1].items",
      where: "Skills · Frameworks",
      before: ["FastAPI", "PyTorch"],
      after: ["PyTorch", "FastAPI"],
      reason: "Lists PyTorch first: this job asks for it.",
    }),
  ],
};

test("review suggested edits and create a tailored version (T5.3)", async ({ page, request }) => {
  tailoredId = await createResume(request, `E2E tailored ${Date.now()}`);
  let applied: Record<string, unknown> | null = null;
  await page.route("**/api/v1/tailor", (route) =>
    route.fulfill({ status: 201, json: { ...PROPOSAL, resume_id: id } }),
  );
  await page.route("**/api/v1/tailor/*/apply", async (route) => {
    applied = route.request().postDataJSON();
    await route.fulfill({
      status: 201,
      json: {
        resume: {
          id: tailoredId,
          title: "ML for Acme",
          role_label: "ML",
          template_id: "jake_ats",
          version: 1,
          schema_version: 1,
          duplicated_from: id,
          created_at: "2026-11-25T10:00:00Z",
          updated_at: "2026-11-25T10:00:00Z",
        },
        applied: ["e1", "e3"],
        skipped: [{ edit_id: "e3", reason: "That line changed after the suggestion." }],
        proposal: { ...PROPOSAL, resume_id: id, status: "applied" },
      },
    });
  });

  await page.goto(`/resumes/${id}`);
  await page.getByRole("tab", { name: "Job match" }).click();
  await page.getByLabel("Job description").fill(JD);
  await page.getByRole("button", { name: "Suggest edits for this job" }).click();

  const review = page.getByTestId("tailor-review");
  await expect(review.getByTestId("tailor-score")).toHaveText(/60 → 70/);
  const e1 = review.getByRole("listitem", { name: /^e1:/ });
  await expect(e1.locator("del")).toHaveText("RAG ");
  await expect(e1.locator("ins")).toHaveText("retrieval-augmented generation ");

  // Edits with fact-check notes start unticked; the clean ones are ticked.
  await expect(review.getByRole("checkbox", { name: "Accept e1" })).toBeChecked();
  await expect(review.getByRole("checkbox", { name: "Accept e2" })).not.toBeChecked();
  await expect(review.getByRole("checkbox", { name: "Accept e3" })).toBeChecked();
  await expect(review.getByRole("listitem", { name: /^e2:/ })).toContainText(
    "Drops a number the original had.",
  );

  // Reword e1 in my own words.
  await e1.getByRole("button", { name: "Edit" }).click();
  await e1.getByLabel("Text for e1").fill("Developed a retrieval-augmented generation service.");
  await e1.getByRole("button", { name: "Done" }).click();
  await expect(e1.locator("ins")).toContainText("retrieval-augmented generation");

  await review.getByLabel("New version name").fill("ML for Acme");
  await review.getByRole("button", { name: "Create tailored version (2)" }).click();

  await expect(page).toHaveURL(`/resumes/${tailoredId}`);
  expect(applied).toEqual({
    accepted_edit_ids: ["e1", "e3"],
    edited: { e1: "Developed a retrieval-augmented generation service." },
    title: "ML for Acme",
  });
  await expect(page.getByText(/1 skipped because those lines changed/)).toBeVisible();
});
