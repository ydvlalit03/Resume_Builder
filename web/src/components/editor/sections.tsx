"use client";

import { PlusIcon } from "lucide-react";
import { useId, type ReactNode } from "react";
import {
  Controller,
  useFieldArray,
  useFormContext,
  useWatch,
  type FieldPath,
} from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  newId,
  type AchievementForm,
  type EducationForm,
  type InternshipForm,
  type PositionForm,
  type ProjectForm,
  type ResumeForm,
  type SchoolingForm,
  type SkillForm,
} from "@/lib/resume-form";

import { BulletsField } from "./bullets-field";
import {
  EmptyList,
  FieldShell,
  ItemCard,
  SectionHeader,
  TextAreaField,
  TextField,
  useFieldError,
} from "./fields";

type ListName =
  | "basics.links"
  | "education"
  | "schooling"
  | "internships"
  | "projects"
  | "positions"
  | "skills"
  | "achievements";

const DATE_HINT = "YYYY-MM, e.g. 2025-05";
const END_HINT = "Leave empty for Present";

/** A list section: header with Add, then one ItemCard per entry. */
function ListSection<T extends object>({
  name,
  title,
  description,
  addLabel,
  emptyText,
  newItem,
  titleField,
  fallbackTitle,
  renderItem,
}: {
  name: ListName;
  title: string;
  description?: string;
  addLabel: string;
  emptyText: string;
  newItem: () => T;
  titleField: string;
  fallbackTitle: string;
  renderItem: (index: number) => ReactNode;
}) {
  const { control } = useFormContext<ResumeForm>();
  // keyName: our items already have an `id` field that must be saved as-is.
  const { fields, append, remove, move } = useFieldArray({ control, name, keyName: "key" });

  return (
    <section className="flex flex-col gap-3">
      <SectionHeader
        title={title}
        description={description}
        action={
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => append(newItem() as never)}
          >
            <PlusIcon data-icon="inline-start" />
            {addLabel}
          </Button>
        }
      />
      {fields.length === 0 && <EmptyList>{emptyText}</EmptyList>}
      {fields.map((field, index) => (
        <ListItem
          key={field.key}
          name={name}
          index={index}
          count={fields.length}
          titleField={titleField}
          fallbackTitle={fallbackTitle}
          onMove={move}
          onRemove={() => remove(index)}
        >
          {renderItem(index)}
        </ListItem>
      ))}
    </section>
  );
}

function ListItem({
  name,
  index,
  count,
  titleField,
  fallbackTitle,
  onMove,
  onRemove,
  children,
}: {
  name: ListName;
  index: number;
  count: number;
  titleField: string;
  fallbackTitle: string;
  onMove: (from: number, to: number) => void;
  onRemove: () => void;
  children: ReactNode;
}) {
  const { control } = useFormContext<ResumeForm>();
  const value = useWatch({
    control,
    name: `${name}.${index}.${titleField}` as FieldPath<ResumeForm>,
  });
  // Whole-item errors (e.g. "endYear cannot be earlier than startYear") land on the item.
  const itemError = useFieldError(`${name}.${index}`);
  const title = typeof value === "string" && value.trim() ? value : `${fallbackTitle} ${index + 1}`;
  return (
    <ItemCard
      title={title}
      index={index}
      count={count}
      onMove={onMove}
      onRemove={onRemove}
      error={itemError}
    >
      {children}
    </ItemCard>
  );
}

function Grid({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{children}</div>;
}

function SelectField<V extends string>({
  name,
  label,
  items,
}: {
  name: FieldPath<ResumeForm>;
  label: string;
  items: { value: V; label: string }[];
}) {
  const id = useId();
  const { control } = useFormContext<ResumeForm>();
  const error = useFieldError(name);
  return (
    <FieldShell label={label} htmlFor={id} error={error}>
      <Controller
        control={control}
        name={name}
        render={({ field }) => (
          <Select
            items={items}
            value={field.value as V}
            onValueChange={(v) => field.onChange(v ?? items[0].value)}
          >
            <SelectTrigger id={id} className="w-full" onBlur={field.onBlur}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {items.map((item) => (
                <SelectItem key={item.value} value={item.value}>
                  {item.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      />
    </FieldShell>
  );
}

function CheckboxField({ name, label }: { name: FieldPath<ResumeForm>; label: string }) {
  const id = useId();
  const { control } = useFormContext<ResumeForm>();
  return (
    <Controller
      control={control}
      name={name}
      render={({ field }) => (
        <div className="flex items-center gap-2 self-end pb-2">
          <Checkbox
            id={id}
            checked={field.value === true}
            onCheckedChange={(checked) => field.onChange(checked === true)}
          />
          <Label htmlFor={id} className="font-normal">
            {label}
          </Label>
        </div>
      )}
    />
  );
}

export function BasicsSection() {
  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-3">
        <SectionHeader title="Contact" description="Shown at the top of every template." />
        <Grid>
          <TextField name="basics.name" label="Full name" placeholder="Lalit Yadav" />
          <TextField name="basics.email" label="Email" type="email" placeholder="you@example.com" />
          <TextField name="basics.phone" label="Phone" type="tel" placeholder="+91 98765 43210" />
          <TextField name="basics.location" label="Location" placeholder="Roorkee, India" />
        </Grid>
      </section>

      <ListSection
        name="basics.links"
        title="Links"
        description="GitHub, LinkedIn, portfolio. Full URLs starting with https://"
        addLabel="Add link"
        emptyText="No links yet."
        newItem={() => ({ id: newId("link"), label: "", url: "" })}
        titleField="label"
        fallbackTitle="Link"
        renderItem={(i) => (
          <Grid>
            <TextField name={`basics.links.${i}.label`} label="Label" placeholder="GitHub" />
            <TextField
              name={`basics.links.${i}.url`}
              label="URL"
              type="url"
              placeholder="https://github.com/you"
            />
          </Grid>
        )}
      />

      <section className="flex flex-col gap-3">
        <SectionHeader
          title="Summary"
          description="Optional, 2–3 lines. ATS checkers look for it."
        />
        <SummaryField />
      </section>
    </div>
  );
}

function SummaryField() {
  const { control } = useFormContext<ResumeForm>();
  const summary = useWatch({ control, name: "summary" }) ?? "";
  return (
    <TextAreaField
      name="summary"
      label="Summary"
      rows={3}
      placeholder="B.Tech student at … building …"
      hint={`${summary.length} / 400`}
    />
  );
}

const GRADE_ITEMS = [
  { value: "none", label: "Not shown" },
  { value: "cgpa", label: "CGPA" },
  { value: "percentage", label: "Percentage" },
] as const;

export function EducationSection() {
  return (
    <div className="flex flex-col gap-6">
      <ListSection<EducationForm>
        name="education"
        title="College"
        addLabel="Add degree"
        emptyText="Add your degree: institution, degree, CGPA and years."
        newItem={() => ({
          id: newId("edu"),
          institution: "",
          degree: "",
          gradeType: "cgpa",
          gradeValue: "",
          gradeScale: "10",
          startYear: "",
          endYear: "",
          expected: false,
        })}
        titleField="institution"
        fallbackTitle="Degree"
        renderItem={(i) => <EducationFields index={i} />}
      />

      <ListSection<SchoolingForm>
        name="schooling"
        title="School (Class X / XII)"
        description="Many Indian campus forms and recruiters ask for these."
        addLabel="Add class"
        emptyText="No school results yet."
        newItem={() => ({ id: newId("sch"), level: "XII", board: "", score: "", year: "" })}
        titleField="level"
        fallbackTitle="Class"
        renderItem={(i) => (
          <Grid>
            <TextField name={`schooling.${i}.level`} label="Class" placeholder="XII" />
            <TextField name={`schooling.${i}.board`} label="Board" placeholder="CBSE" />
            <TextField name={`schooling.${i}.score`} label="Score" placeholder="87% or 9.4 CGPA" />
            <TextField name={`schooling.${i}.year`} label="Year" placeholder="2021" />
          </Grid>
        )}
      />
    </div>
  );
}

function EducationFields({ index: i }: { index: number }) {
  const { control } = useFormContext<ResumeForm>();
  const gradeType = useWatch({ control, name: `education.${i}.gradeType` });
  return (
    <Grid>
      <TextField
        name={`education.${i}.institution`}
        label="Institution"
        placeholder="IIT Roorkee"
      />
      <TextField
        name={`education.${i}.degree`}
        label="Degree"
        placeholder="B.Tech, Computer Science"
      />
      <SelectField name={`education.${i}.gradeType`} label="Grade" items={[...GRADE_ITEMS]} />
      {gradeType === "cgpa" && (
        <div className="grid grid-cols-2 gap-3">
          <TextField name={`education.${i}.gradeValue`} label="CGPA" placeholder="8.1" />
          <TextField name={`education.${i}.gradeScale`} label="Out of" placeholder="10" />
        </div>
      )}
      {gradeType === "percentage" && (
        <TextField name={`education.${i}.gradeValue`} label="Percentage" placeholder="87" />
      )}
      {gradeType === "none" && <div />}
      <TextField name={`education.${i}.startYear`} label="Start year" placeholder="2023" />
      <div className="grid grid-cols-2 gap-3">
        <TextField name={`education.${i}.endYear`} label="End year" placeholder="2027" />
        <CheckboxField name={`education.${i}.expected`} label="Expected" />
      </div>
    </Grid>
  );
}

export function InternshipsSection() {
  return (
    <ListSection<InternshipForm>
      name="internships"
      title="Internships"
      addLabel="Add internship"
      emptyText="No internships yet. Projects matter more for freshers anyway."
      newItem={() => ({
        id: newId("intern"),
        company: "",
        role: "",
        start: "",
        end: "",
        location: "",
        bullets: [],
      })}
      titleField="company"
      fallbackTitle="Internship"
      renderItem={(i) => (
        <>
          <Grid>
            <TextField
              name={`internships.${i}.company`}
              label="Company"
              placeholder="Acme AI Labs"
            />
            <TextField name={`internships.${i}.role`} label="Role" placeholder="ML Intern" />
            <TextField
              name={`internships.${i}.start`}
              label="Start"
              placeholder="2025-05"
              hint={DATE_HINT}
            />
            <TextField
              name={`internships.${i}.end`}
              label="End"
              placeholder="2025-07"
              hint={END_HINT}
            />
            <TextField
              name={`internships.${i}.location`}
              label="Location"
              placeholder="Bengaluru / Remote"
            />
          </Grid>
          <BulletsField name={`internships.${i}.bullets`} />
        </>
      )}
    />
  );
}

const CONTEXT_ITEMS = [
  { value: "", label: "Not shown" },
  { value: "personal", label: "Personal" },
  { value: "course", label: "Course" },
  { value: "club", label: "Club" },
  { value: "hackathon", label: "Hackathon" },
] as const;

export function ProjectsSection() {
  return (
    <ListSection<ProjectForm>
      name="projects"
      title="Projects"
      description="The heart of a fresher resume. 2–3 bullets each."
      addLabel="Add project"
      emptyText="No projects yet."
      newItem={() => ({
        id: newId("prj"),
        title: "",
        context: "",
        contextDetail: "",
        stackText: "",
        repo: "",
        liveUrl: "",
        start: "",
        end: "",
        bullets: [],
      })}
      titleField="title"
      fallbackTitle="Project"
      renderItem={(i) => (
        <>
          <Grid>
            <TextField name={`projects.${i}.title`} label="Title" placeholder="RAG chatbot" />
            <TextField
              name={`projects.${i}.stackText`}
              label="Tech stack"
              placeholder="Python, LangChain, FastAPI"
              hint="Comma-separated"
            />
            <SelectField
              name={`projects.${i}.context`}
              label="Context"
              items={[...CONTEXT_ITEMS]}
            />
            <TextField
              name={`projects.${i}.contextDetail`}
              label="Context detail"
              placeholder="Inter IIT Tech Meet"
            />
            <TextField
              name={`projects.${i}.repo`}
              label="Repo URL"
              type="url"
              placeholder="https://github.com/you/repo"
            />
            <TextField
              name={`projects.${i}.liveUrl`}
              label="Live URL"
              type="url"
              placeholder="https://…"
            />
            <TextField
              name={`projects.${i}.start`}
              label="Start"
              placeholder="2025-01"
              hint={DATE_HINT}
            />
            <TextField name={`projects.${i}.end`} label="End" placeholder="2025-03" />
          </Grid>
          <BulletsField name={`projects.${i}.bullets`} />
        </>
      )}
    />
  );
}

export function PositionsSection() {
  return (
    <ListSection<PositionForm>
      name="positions"
      title="Positions of responsibility"
      description="Clubs, fests, student bodies."
      addLabel="Add position"
      emptyText="No positions yet."
      newItem={() => ({ id: newId("por"), role: "", org: "", start: "", end: "", bullets: [] })}
      titleField="role"
      fallbackTitle="Position"
      renderItem={(i) => (
        <>
          <Grid>
            <TextField name={`positions.${i}.role`} label="Role" placeholder="Secretary" />
            <TextField
              name={`positions.${i}.org`}
              label="Organisation"
              placeholder="Robotics Club"
            />
            <TextField
              name={`positions.${i}.start`}
              label="Start"
              placeholder="2024-04"
              hint={DATE_HINT}
            />
            <TextField
              name={`positions.${i}.end`}
              label="End"
              placeholder="2025-04"
              hint={END_HINT}
            />
          </Grid>
          <BulletsField name={`positions.${i}.bullets`} />
        </>
      )}
    />
  );
}

export function SkillsSection() {
  return (
    <ListSection<SkillForm>
      name="skills"
      title="Skills"
      description="One row per category, in the order you want them shown."
      addLabel="Add category"
      emptyText="No skills yet. Try Languages, Frameworks, Tools."
      newItem={() => ({ id: newId("sk"), category: "", itemsText: "" })}
      titleField="category"
      fallbackTitle="Category"
      renderItem={(i) => (
        <Grid>
          <TextField name={`skills.${i}.category`} label="Category" placeholder="Languages" />
          <TextField
            name={`skills.${i}.itemsText`}
            label="Items"
            placeholder="Python, C++, SQL"
            hint="Comma-separated"
          />
        </Grid>
      )}
    />
  );
}

export function AchievementsSection() {
  return (
    <ListSection<AchievementForm>
      name="achievements"
      title="Achievements"
      addLabel="Add achievement"
      emptyText="Ranks, scholarships, competition wins."
      newItem={() => ({ id: newId("ach"), text: "" })}
      titleField="text"
      fallbackTitle="Achievement"
      renderItem={(i) => (
        <TextAreaField
          name={`achievements.${i}.text`}
          label="Achievement"
          rows={2}
          placeholder="JEE Advanced AIR 2345 among 1.8 lakh candidates"
        />
      )}
    />
  );
}

export function InterestsSection() {
  return (
    <section className="flex flex-col gap-3">
      <SectionHeader title="Areas of interest" />
      <TextField
        name="interestsText"
        label="Interests"
        placeholder="Machine Learning, Distributed Systems"
        hint="Comma-separated"
      />
    </section>
  );
}
