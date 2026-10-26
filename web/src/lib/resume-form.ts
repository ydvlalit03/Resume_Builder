/**
 * The editor's form model and its conversion to and from the API's ResumeData (HLD §5.1).
 *
 * The form keeps every input as a string (numbers, comma lists, optional fields), so a
 * half-typed value never turns into NaN or vanishes. `toApi` converts back and leaves
 * validation to the backend: its 422 errors are mapped onto form fields by
 * `fieldForErrorLoc`, so the Pydantic schema stays the only set of rules.
 */
import type { Schemas } from "@/lib/api/client";

type ResumeData = Schemas["ResumeData"];
type Bullet = Schemas["Bullet"];
export type ProjectContext = NonNullable<Schemas["Project"]["context"]>;
export type GradeType = "none" | "cgpa" | "percentage";

export type BulletForm = Bullet;
export type LinkForm = { id: string; label: string; url: string };
export type EducationForm = {
  id: string;
  institution: string;
  degree: string;
  gradeType: GradeType;
  gradeValue: string;
  gradeScale: string;
  startYear: string;
  endYear: string;
  expected: boolean;
};
export type SchoolingForm = {
  id: string;
  level: string;
  board: string;
  score: string;
  year: string;
};
export type InternshipForm = {
  id: string;
  company: string;
  role: string;
  start: string;
  end: string;
  location: string;
  bullets: BulletForm[];
};
export type ProjectForm = {
  id: string;
  title: string;
  context: ProjectContext | "";
  contextDetail: string;
  stackText: string;
  repo: string;
  liveUrl: string;
  start: string;
  end: string;
  bullets: BulletForm[];
};
export type PositionForm = {
  id: string;
  role: string;
  org: string;
  start: string;
  end: string;
  bullets: BulletForm[];
};
export type SkillForm = { id: string; category: string; itemsText: string };
export type AchievementForm = { id: string; text: string };

export type ResumeForm = {
  basics: { name: string; email: string; phone: string; location: string; links: LinkForm[] };
  summary: string;
  education: EducationForm[];
  schooling: SchoolingForm[];
  internships: InternshipForm[];
  projects: ProjectForm[];
  positions: PositionForm[];
  skills: SkillForm[];
  achievements: AchievementForm[];
  interestsText: string;
  // Not edited yet (section reorder/hide is T4.5); carried through unchanged.
  layout: ResumeData["layout"];
};

/** Short, stable ids for new list items and bullets (HLD §5.1: ids beat array indexes). */
export function newId(prefix: string): string {
  return `${prefix}_${crypto.randomUUID().replaceAll("-", "").slice(0, 10)}`;
}

const str = (v: string | number | null | undefined) => (v == null ? "" : String(v));
const joinList = (items: string[] | undefined) => (items ?? []).join(", ");

export function toForm(data: ResumeData): ResumeForm {
  return {
    basics: {
      name: data.basics.name,
      email: data.basics.email,
      phone: data.basics.phone,
      location: data.basics.location,
      links: (data.basics.links ?? []).map((l) => ({
        id: l.id ?? newId("link"),
        label: l.label,
        url: l.url,
      })),
    },
    summary: str(data.summary),
    education: (data.education ?? []).map((e) => ({
      id: e.id,
      institution: e.institution,
      degree: e.degree,
      gradeType: e.grade?.type ?? "none",
      gradeValue: str(e.grade?.value),
      gradeScale: e.grade?.type === "cgpa" ? str(e.grade.scale) : "10",
      startYear: str(e.startYear),
      endYear: str(e.endYear),
      expected: e.expected,
    })),
    schooling: (data.schooling ?? []).map((s) => ({ ...s, year: str(s.year) })),
    internships: (data.internships ?? []).map((i) => ({
      id: i.id,
      company: i.company,
      role: i.role,
      start: i.start,
      end: str(i.end),
      location: str(i.location),
      bullets: i.bullets ?? [],
    })),
    projects: (data.projects ?? []).map((p) => ({
      id: p.id,
      title: p.title,
      context: p.context ?? "",
      contextDetail: str(p.contextDetail),
      stackText: joinList(p.stack),
      repo: str(p.repo),
      liveUrl: str(p.liveUrl),
      start: str(p.start),
      end: str(p.end),
      bullets: p.bullets ?? [],
    })),
    positions: (data.positions ?? []).map((p) => ({
      id: p.id,
      role: p.role,
      org: p.org,
      start: str(p.start),
      end: str(p.end),
      bullets: p.bullets ?? [],
    })),
    skills: (data.skills ?? []).map((s) => ({
      id: s.id,
      category: s.category,
      itemsText: joinList(s.items),
    })),
    achievements: data.achievements ?? [],
    interestsText: joinList(data.interests),
    layout: data.layout ?? { order: [], hidden: [] },
  };
}

/** "" -> null, for optional fields. */
const opt = (v: string) => (v.trim() === "" ? null : v);
const splitList = (v: string) =>
  v
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

/**
 * A number when the text is one, otherwise the raw text. Sending the text lets the backend
 * reject it with a precise 422 ("valid number") on the right field, instead of the client
 * silently turning "8,1" into null.
 */
function num(v: string): number {
  const t = v.trim();
  return (t !== "" && Number.isFinite(Number(t)) ? Number(t) : t) as number;
}
const optNum = (v: string): number | null => (v.trim() === "" ? null : num(v));

function grade(e: EducationForm): Schemas["Education"]["grade"] {
  if (e.gradeType === "cgpa") {
    return { type: "cgpa", value: num(e.gradeValue), scale: num(e.gradeScale || "10") };
  }
  if (e.gradeType === "percentage") return { type: "percentage", value: num(e.gradeValue) };
  return null;
}

export function toApi(form: ResumeForm): ResumeData {
  return {
    basics: { ...form.basics, links: form.basics.links.map((l) => ({ ...l })) },
    summary: opt(form.summary),
    education: form.education.map((e) => ({
      id: e.id,
      institution: e.institution,
      degree: e.degree,
      grade: grade(e),
      startYear: num(e.startYear),
      endYear: optNum(e.endYear),
      expected: e.expected,
    })),
    schooling: form.schooling.map((s) => ({ ...s, year: num(s.year) })),
    internships: form.internships.map((i) => ({
      ...i,
      end: opt(i.end),
      location: opt(i.location),
    })),
    projects: form.projects.map(({ stackText, ...p }) => ({
      ...p,
      context: p.context === "" ? null : p.context,
      contextDetail: opt(p.contextDetail),
      stack: splitList(stackText),
      repo: opt(p.repo),
      liveUrl: opt(p.liveUrl),
      start: opt(p.start),
      end: opt(p.end),
    })),
    positions: form.positions.map((p) => ({ ...p, start: opt(p.start), end: opt(p.end) })),
    skills: form.skills.map(({ itemsText, ...s }) => ({ ...s, items: splitList(itemsText) })),
    achievements: form.achievements,
    interests: splitList(form.interestsText),
    layout: form.layout,
  };
}

/** A validation problem from the API, placed on a form field when one matches. */
export type FieldIssue = { field: string; label: string; message: string };

const LIST_FIELDS: Record<string, string> = {
  stack: "stackText",
  items: "itemsText",
};

/**
 * Map a Pydantic error location (after `["body", "data"]`) to a form field name.
 *   ["projects", 0, "stack", 2]           -> "projects.0.stackText"
 *   ["education", 1, "grade", "cgpa", "value"] -> "education.1.gradeValue"
 *   ["education", 1]  (model validator: year order) -> "education.1.endYear"
 */
export function fieldForErrorLoc(loc: (string | number)[]): string {
  const [section, index, key, ...rest] = loc;
  if (section === "interests") return "interestsText";
  if (section === "summary") return "summary";
  if (index === undefined) return String(section);

  const base = `${section}.${index}`;
  if (section === "basics") return [section, ...loc.slice(1)].join(".");
  if (key === undefined) return section === "education" ? `${base}.endYear` : base;
  if (key === "grade") {
    // The union tag ("cgpa" / "percentage") appears in the path; skip it.
    const leaf = rest.find((p) => p === "value" || p === "scale");
    return leaf === "scale" ? `${base}.gradeScale` : `${base}.gradeValue`;
  }
  if (typeof key === "string" && key in LIST_FIELDS) return `${base}.${LIST_FIELDS[key]}`;
  return [base, key, ...rest].join(".");
}

const SECTION_LABELS: Record<string, string> = {
  basics: "Basics",
  summary: "Summary",
  education: "Education",
  schooling: "School",
  internships: "Internships",
  projects: "Projects",
  positions: "Positions",
  skills: "Skills",
  achievements: "Achievements",
  interests: "Interests",
};

/** "projects.0.bullets.1.text" -> "Projects › #1 › bullets › #2 › text" */
export function labelForLoc(loc: (string | number)[]): string {
  return loc
    .map((p, i) => (typeof p === "number" ? `#${p + 1}` : i === 0 ? (SECTION_LABELS[p] ?? p) : p))
    .join(" › ");
}

/** Which editor tab a form field lives on. Schooling is edited on the Education tab. */
export function tabForField(field: string): string {
  const section = field.split(".")[0];
  if (section === "schooling") return "education";
  if (section === "summary") return "basics";
  if (section === "interestsText") return "interests";
  return section;
}
