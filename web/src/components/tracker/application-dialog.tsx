"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage, type Schemas } from "@/lib/api/client";
import {
  createApplication,
  deleteApplication,
  getApplication,
  listResumes,
  queryKeys,
  updateApplication,
} from "@/lib/api/queries";

import { dateInputValue, isoFromDateInput, STAGES, stageLabel, type Stage } from "./stages";

type Application = Schemas["ApplicationResponse"];
type FormValues = {
  company: string;
  title: string;
  url: string;
  resume_id: string;
  stage: Stage;
  applied_on: string;
  source: string;
  notes: string;
};

const selectClass =
  "h-8 w-full rounded-lg border border-input bg-transparent px-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

function defaults(app: Application | null, stage: Stage): FormValues {
  return {
    company: app?.company ?? "",
    title: app?.title ?? "",
    url: app?.url ?? "",
    resume_id: app?.resume_id ?? "",
    stage: app?.stage ?? stage,
    applied_on: dateInputValue(app?.applied_at),
    source: app?.source ?? "",
    notes: app?.notes ?? "",
  };
}

/** Add a card (application === null) or edit one, with its stage history. */
export function ApplicationDialog({
  open,
  application,
  initialStage = "applied",
  onClose,
}: {
  open: boolean;
  application: Application | null;
  initialStage?: Stage;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const form = useForm<FormValues>({ defaultValues: defaults(application, initialStage) });
  const { errors } = form.formState;
  const resumes = useQuery({ queryKey: queryKeys.resumes, queryFn: listResumes, enabled: open });
  const detail = useQuery({
    queryKey: queryKeys.application(application?.id ?? "new"),
    queryFn: () => getApplication(application!.id),
    enabled: open && application !== null,
  });

  useEffect(() => {
    if (open) form.reset(defaults(application, initialStage));
  }, [open, application, initialStage, form]);

  const done = (message: string) => {
    toast.success(message);
    void queryClient.invalidateQueries({ queryKey: queryKeys.applications });
    void queryClient.invalidateQueries({ queryKey: queryKeys.responseRates });
    onClose();
  };

  const save = useMutation({
    mutationFn: (v: FormValues) => {
      const body = {
        company: v.company.trim(),
        title: v.title.trim(),
        url: v.url.trim() || null,
        resume_id: v.resume_id || null,
        stage: v.stage,
        applied_at: isoFromDateInput(v.applied_on),
        source: v.source.trim() || null,
        notes: v.notes,
      };
      return application ? updateApplication(application.id, body) : createApplication(body);
    },
    onSuccess: (saved) => done(application ? "Saved" : `Added ${saved.company}`),
    onError: (error) => toast.error(errorMessage(error)),
  });

  const remove = useMutation({
    mutationFn: () => deleteApplication(application!.id),
    onSuccess: () => done("Application deleted"),
    onError: (error) => toast.error(errorMessage(error)),
  });

  const required = { validate: (v: string) => v.trim() !== "" || "Required" };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
        <form className="flex flex-col gap-3" onSubmit={form.handleSubmit((v) => save.mutate(v))}>
          <DialogHeader>
            <DialogTitle>{application ? application.company : "Add application"}</DialogTitle>
            <DialogDescription>
              Log every application, including older ones: they set the baseline response rate.
            </DialogDescription>
          </DialogHeader>

          <div className="grid gap-3 sm:grid-cols-2">
            <Field id="app-company" label="Company" error={errors.company?.message}>
              <Input id="app-company" autoFocus {...form.register("company", required)} />
            </Field>
            <Field id="app-title" label="Role" error={errors.title?.message}>
              <Input id="app-title" placeholder="ML Intern" {...form.register("title", required)} />
            </Field>
            <Field id="app-stage" label="Stage">
              <select id="app-stage" className={selectClass} {...form.register("stage")}>
                {STAGES.map((s) => (
                  <option key={s.value} value={s.value}>
                    {s.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field id="app-applied" label="Applied on">
              <Input id="app-applied" type="date" {...form.register("applied_on")} />
            </Field>
            <Field id="app-resume" label="Resume version sent">
              <select id="app-resume" className={selectClass} {...form.register("resume_id")}>
                <option value="">Not recorded</option>
                {(resumes.data ?? []).map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.title}
                  </option>
                ))}
              </select>
            </Field>
            <Field id="app-source" label="Source">
              <Input
                id="app-source"
                placeholder="LinkedIn, referral…"
                {...form.register("source")}
              />
            </Field>
          </div>
          <Field id="app-url" label="Job link">
            <Input id="app-url" type="url" placeholder="https://" {...form.register("url")} />
          </Field>
          <Field id="app-notes" label="Notes">
            <Textarea id="app-notes" rows={3} {...form.register("notes")} />
          </Field>

          {application && detail.data && (
            <div className="text-xs text-muted-foreground">
              <p className="mb-1 font-medium text-foreground">History</p>
              <ol className="flex flex-col gap-0.5" aria-label="Stage history">
                {detail.data.history.map((h) => (
                  <li key={h.created_at + h.to_stage}>
                    {new Date(h.created_at).toLocaleDateString("en-IN", { dateStyle: "medium" })}
                    {" · "}
                    {h.from_stage ? `${stageLabel(h.from_stage)} → ` : "Added as "}
                    {stageLabel(h.to_stage)}
                  </li>
                ))}
              </ol>
            </div>
          )}

          <DialogFooter className="gap-2">
            {application && (
              <Button
                type="button"
                variant="destructive"
                className="sm:mr-auto"
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
              >
                Delete
              </Button>
            )}
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {save.isPending ? "Saving…" : application ? "Save" : "Add"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Field({
  id,
  label,
  error,
  children,
}: {
  id: string;
  label: string;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
