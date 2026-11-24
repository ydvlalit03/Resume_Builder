import { expect, test } from "@playwright/test";

import { createResume, deleteResume } from "./helpers";

let id: string;

test.beforeEach(async ({ request }) => {
  id = await createResume(request, `E2E match ${Date.now()}`);
});

test.afterEach(async ({ request }) => {
  await deleteResume(request, id);
});

const JD =
  "Machine Learning Intern. Requirements: Python, PyTorch or TensorFlow, Docker, AWS. " +
  "Nice to have: Kubernetes.";

const skill = (
  name: string,
  status: "demonstrated" | "listed" | "missing",
  importance: "required" | "preferred",
  points: number,
  weight: number,
  evidence: { where: string; text: string }[] = [],
) => ({
  name,
  status,
  importance,
  source: "lexicon",
  jd_evidence: `Requirements: ${name}`,
  evidence,
  points,
  weight,
});

test("paste a JD and see an explainable match (T5.1)", async ({ page }) => {
  let sent: Record<string, unknown> | null = null;
  await page.route("**/api/v1/match", async (route) => {
    sent = route.request().postDataJSON();
    await route.fulfill({
      json: {
        score: 64,
        points: 5.5,
        possible: 9,
        counts: { demonstrated: 2, listed: 1, missing: 2 },
        skills: [
          skill("AWS", "missing", "required", 0, 2),
          skill("Kubernetes", "missing", "preferred", 0, 1),
          skill("PyTorch or TensorFlow", "listed", "required", 1.5, 2, [
            { where: "Skills · Frameworks & Libraries", text: "FastAPI, PyTorch" },
          ]),
          skill("Docker", "demonstrated", "required", 2, 2, [
            { where: "Projects · Pathway RAG Chatbot", text: "Stack: LangChain, Docker" },
          ]),
          skill("Python", "demonstrated", "required", 2, 2),
        ],
        llm_used: true,
        note: null,
        dropped: [],
        generation_id: null,
      },
    });
  });

  await page.goto(`/resumes/${id}`);
  await page.getByRole("tab", { name: "Job match" }).click();
  const check = page.getByRole("button", { name: "Check match" });
  await expect(check).toBeDisabled();
  await page.getByLabel("Job description").fill(JD);
  await check.click();

  await expect(page.getByTestId("match-score")).toHaveText("64/100");
  expect(sent).toEqual({ resume_id: id, jd_text: JD, use_llm: true });

  const result = page.getByRole("region", { name: "Match result" });
  await expect(result.getByRole("list", { name: "Missing" }).getByRole("listitem")).toHaveCount(2);
  const listed = result.getByRole("list", { name: "Listed only" });
  await expect(listed).toContainText("PyTorch or TensorFlow");
  await expect(listed).toContainText("Skills · Frameworks & Libraries: FastAPI, PyTorch");
  await expect(listed).toContainText("1.5/2 pts");
  await expect(result.getByRole("list", { name: "Demonstrated" })).toContainText(
    "Projects · Pathway RAG Chatbot",
  );

  // The JD and the result survive switching tabs.
  await page.getByRole("tab", { name: "Projects" }).click();
  await page.getByRole("tab", { name: "Job match" }).click();
  await expect(page.getByLabel("Job description")).toHaveValue(JD);
  await expect(page.getByTestId("match-score")).toHaveText("64/100");
  await expect(page.getByRole("button", { name: "Check again" })).toBeVisible();
});
