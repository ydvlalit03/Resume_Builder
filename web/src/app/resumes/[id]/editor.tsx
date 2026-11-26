"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeftIcon } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { FormProvider, useForm } from "react-hook-form";

import { AiEditorContext } from "@/components/editor/ai-panel";
import { JobMatchSection } from "@/components/editor/job-match";
import { LayoutSection } from "@/components/editor/layout-section";
import { MaxBulletCharsContext } from "@/components/editor/bullets-field";
import { ShortenWithAi } from "@/components/editor/shorten-with-ai";
import { ExportButton } from "@/components/editor/export-button";
import { SaveStatusBadge } from "@/components/editor/save-status";
import { TemplatePicker } from "@/components/editor/template-picker";
import {
  AchievementsSection,
  BasicsSection,
  EducationSection,
  InterestsSection,
  InternshipsSection,
  PositionsSection,
  ProjectsSection,
  SkillsSection,
} from "@/components/editor/sections";
import { useAutosave } from "@/components/editor/use-autosave";
import { PdfPreview } from "@/components/preview/pdf-preview";
import { useCompile } from "@/components/preview/use-compile";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError, errorMessage, type Schemas } from "@/lib/api/client";
import { getResume, listTemplates, queryKeys } from "@/lib/api/queries";
import { tabForField, toForm, type ResumeForm } from "@/lib/resume-form";

type ResumeResponse = Schemas["ResumeResponse"];

const TABS = [
  { value: "basics", label: "Basics", Section: BasicsSection },
  { value: "education", label: "Education", Section: EducationSection },
  { value: "internships", label: "Internships", Section: InternshipsSection },
  { value: "projects", label: "Projects", Section: ProjectsSection },
  { value: "positions", label: "Positions", Section: PositionsSection },
  { value: "skills", label: "Skills", Section: SkillsSection },
  { value: "achievements", label: "Achievements", Section: AchievementsSection },
  { value: "interests", label: "Interests", Section: InterestsSection },
  { value: "layout", label: "Layout", Section: LayoutSection },
  { value: "match", label: "Job match", Section: JobMatchSection },
] as const;

export function Editor({ id }: { id: string }) {
  const { data, error, isPending, isError } = useQuery({
    queryKey: queryKeys.resume(id),
    queryFn: () => getResume(id),
  });

  if (isPending) return <EditorSkeleton />;
  if (isError) {
    const notFound = error instanceof ApiError && (error.status === 404 || error.status === 422);
    return (
      <main className="mx-auto flex max-w-md flex-1 flex-col items-center justify-center gap-4 p-6">
        <p className="text-sm text-muted-foreground">
          {notFound ? "This resume does not exist or was deleted." : errorMessage(error)}
        </p>
        <Link href="/" className={buttonVariants({ variant: "outline" })}>
          Back to resumes
        </Link>
      </main>
    );
  }
  // Keyed by id: the form initialises once per resume and is never reset by refetches.
  return <EditorForm key={data.id} resume={data} />;
}

function EditorForm({ resume }: { resume: ResumeResponse }) {
  const form = useForm<ResumeForm>({ defaultValues: toForm(resume.data) });
  // ?tab=match opens a tab directly (the Jobs page links here). This form only renders
  // in the browser, after the resume loads, so `window` is always there.
  const [tab, setTab] = useState<string>(() => {
    const wanted = new URLSearchParams(window.location.search).get("tab");
    return wanted && TABS.some((t) => t.value === wanted) ? wanted : "basics";
  });
  const compile = useCompile(resume.id);
  // Recompile 2 s after each successful save (HLD §9), never on unsaved or invalid input.
  const autosave = useAutosave({ resume, form, onSaved: compile.schedule });
  const refresh = async () => {
    await autosave.flush();
    await compile.compileNow();
  };

  const [templateId, setTemplateId] = useState(resume.template_id);
  const templates = useQuery({ queryKey: queryKeys.templates, queryFn: listTemplates });
  const maxBulletChars = templates.data?.find((t) => t.id === templateId)?.max_bullet_chars ?? null;
  const switchTemplate = (id: string) => {
    setTemplateId(id);
    // Same data, new design: show it now rather than after the 2 s debounce.
    void compile.compileNow();
  };

  const ai = useMemo(
    () => ({ resumeId: resume.id, flush: autosave.flush }),
    [resume.id, autosave.flush],
  );

  const issuesByTab = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const issue of autosave.issues) {
      const t = tabForField(issue.field);
      counts[t] = (counts[t] ?? 0) + 1;
    }
    return counts;
  }, [autosave.issues]);

  return (
    <FormProvider {...form}>
      <AiEditorContext value={ai}>
        <MaxBulletCharsContext value={maxBulletChars}>
          <div className="flex h-dvh flex-col">
            <header className="flex items-center gap-3 border-b px-4 py-2">
              <Link
                href="/"
                aria-label="All resumes"
                className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
              >
                <ArrowLeftIcon />
              </Link>
              <div className="min-w-0 flex-1">
                <h1 className="truncate text-sm font-semibold">{resume.title}</h1>
                <p className="truncate text-xs text-muted-foreground">{resume.role_label}</p>
              </div>
              <SaveStatusBadge
                status={autosave.status}
                issueCount={autosave.issues.length}
                onRetry={() => void autosave.flush()}
              />
              <TemplatePicker
                resumeId={resume.id}
                templateId={templateId}
                onChanged={switchTemplate}
              />
              <ExportButton resumeId={resume.id} beforeExport={autosave.flush} />
            </header>

            <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-2">
              <div className="min-h-0 overflow-y-auto border-r p-4">
                {autosave.status === "conflict" && (
                  <Alert variant="destructive" className="mb-4">
                    <AlertTitle>This resume was changed in another tab or window</AlertTitle>
                    <AlertDescription className="flex flex-col items-start gap-2">
                      Your latest edits here were not saved. Reload to continue from the saved
                      version.
                      <Button size="sm" variant="outline" onClick={() => void autosave.reload()}>
                        Reload latest
                      </Button>
                    </AlertDescription>
                  </Alert>
                )}
                {autosave.status === "error" && autosave.errorText && (
                  <Alert variant="destructive" className="mb-4">
                    <AlertTitle>Could not save</AlertTitle>
                    <AlertDescription>{autosave.errorText}</AlertDescription>
                  </Alert>
                )}
                {autosave.issues.length > 0 && (
                  <Alert className="mb-4">
                    <AlertTitle>Fix these to save</AlertTitle>
                    <AlertDescription>
                      <ul className="list-disc pl-4">
                        {autosave.issues.map((issue) => (
                          <li key={`${issue.field}:${issue.message}`}>
                            <button
                              type="button"
                              className="text-left underline-offset-2 hover:underline"
                              onClick={() => setTab(tabForField(issue.field))}
                            >
                              {issue.label}: {issue.message}
                            </button>
                          </li>
                        ))}
                      </ul>
                    </AlertDescription>
                  </Alert>
                )}

                <Tabs value={tab} onValueChange={(v) => setTab(String(v))}>
                  <TabsList className="h-auto flex-wrap">
                    {TABS.map((t) => (
                      <TabsTrigger key={t.value} value={t.value}>
                        {t.label}
                        {issuesByTab[t.value] ? (
                          <span className="rounded-full bg-destructive px-1.5 text-[10px] leading-4 text-white">
                            {issuesByTab[t.value]}
                          </span>
                        ) : null}
                      </TabsTrigger>
                    ))}
                  </TabsList>
                  {TABS.map(({ value, Section }) => (
                    <TabsContent key={value} value={value} className="pt-4">
                      <Section />
                    </TabsContent>
                  ))}
                </Tabs>
              </div>

              <aside className="hidden min-h-0 flex-col bg-muted/40 lg:flex">
                <PdfPreview
                  result={compile.result}
                  error={compile.error}
                  compiling={compile.compiling}
                  onRefresh={() => void refresh()}
                  overflowAction={(longest) => <ShortenWithAi bullets={longest} />}
                />
              </aside>
            </div>
          </div>
        </MaxBulletCharsContext>
      </AiEditorContext>
    </FormProvider>
  );
}

export function EditorSkeleton() {
  return (
    <div className="flex h-dvh flex-col">
      <div className="border-b px-4 py-3">
        <Skeleton className="h-6 w-48" />
      </div>
      <div className="grid flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-2">
        <div className="flex flex-col gap-3">
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
        <Skeleton className="hidden h-full lg:block" />
      </div>
    </div>
  );
}
