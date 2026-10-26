"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PlusIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { errorMessage } from "@/lib/api/client";
import { createResume, listTemplates, queryKeys } from "@/lib/api/queries";

type FormValues = { title: string; role_label: string; template_id: string };

export function CreateResumeDialog() {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const router = useRouter();
  const form = useForm<FormValues>({
    defaultValues: { title: "", role_label: "", template_id: "" },
  });
  const templates = useQuery({ queryKey: queryKeys.templates, queryFn: listTemplates });
  const templateItems = (templates.data ?? []).map((t) => ({ value: t.id, label: t.name }));

  const mutation = useMutation({
    mutationFn: createResume,
    onSuccess: (created) => {
      queryClient.setQueryData(queryKeys.resume(created.id), created);
      toast.success(`Created “${created.title}”`);
      setOpen(false);
      form.reset();
      router.push(`/resumes/${created.id}`);
    },
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.resumes }),
  });

  const { errors } = form.formState;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button />}>
        <PlusIcon data-icon="inline-start" />
        New resume
      </DialogTrigger>
      <DialogContent>
        <form
          className="flex flex-col gap-4"
          onSubmit={form.handleSubmit((values) =>
            mutation.mutate({
              title: values.title.trim(),
              role_label: values.role_label.trim(),
              // Until the user picks one, use the first template the API lists.
              template_id: values.template_id || templateItems[0]?.value || "",
            }),
          )}
        >
          <DialogHeader>
            <DialogTitle>New resume</DialogTitle>
            <DialogDescription>
              One version per role you apply for. The role goes into the PDF filename.
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col gap-2">
            <Label htmlFor="new-title">Title</Label>
            <Input
              id="new-title"
              placeholder="ML Engineer at startups"
              autoFocus
              aria-invalid={errors.title ? true : undefined}
              {...form.register("title", { validate: (v) => v.trim() !== "" || "Required" })}
            />
            {errors.title && <p className="text-xs text-destructive">{errors.title.message}</p>}
          </div>

          <div className="flex flex-col gap-2">
            <Label htmlFor="new-role">Role</Label>
            <Input
              id="new-role"
              placeholder="ML Engineer"
              aria-invalid={errors.role_label ? true : undefined}
              {...form.register("role_label", { validate: (v) => v.trim() !== "" || "Required" })}
            />
            {errors.role_label ? (
              <p className="text-xs text-destructive">{errors.role_label.message}</p>
            ) : (
              <p className="text-xs text-muted-foreground">
                Exports as Name_ML_Engineer_Resume.pdf
              </p>
            )}
          </div>

          <div className="flex flex-col gap-2">
            <Label>Template</Label>
            <Controller
              control={form.control}
              name="template_id"
              render={({ field }) => (
                <Select
                  items={templateItems}
                  value={field.value || templateItems[0]?.value || null}
                  onValueChange={(v) => field.onChange(v ?? "")}
                >
                  <SelectTrigger className="w-full" disabled={templateItems.length === 0}>
                    <SelectValue placeholder={templates.isError ? "Could not load" : "Loading…"} />
                  </SelectTrigger>
                  <SelectContent>
                    {templateItems.map((t) => (
                      <SelectItem key={t.value} value={t.value}>
                        {t.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            />
            <p className="text-xs text-muted-foreground">You can switch any time; data stays.</p>
          </div>

          <DialogFooter>
            <Button type="submit" disabled={mutation.isPending || templateItems.length === 0}>
              {mutation.isPending ? "Creating…" : "Create"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
