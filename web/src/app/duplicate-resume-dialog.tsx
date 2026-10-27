"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { duplicateResume, queryKeys } from "@/lib/api/queries";

type FormValues = { title: string; role_label: string };

/** Copy a version for another role (F7). The copy is independent: editing one never
 * changes the other. Opens the new copy in the editor. */
export function DuplicateResumeDialog({
  resume,
  onClose,
}: {
  resume: Schemas["ResumeSummary"] | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const form = useForm<FormValues>({ defaultValues: { title: "", role_label: "" } });
  const { errors } = form.formState;

  useEffect(() => {
    if (resume) form.reset({ title: "", role_label: "" });
  }, [resume, form]);

  const mutation = useMutation({
    mutationFn: (values: FormValues) => duplicateResume(resume!.id, values),
    onSuccess: (created) => {
      queryClient.setQueryData(queryKeys.resume(created.id), created);
      toast.success(`Created “${created.title}” from “${resume?.title}”`);
      onClose();
      router.push(`/resumes/${created.id}`);
    },
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.resumes }),
  });

  return (
    <Dialog open={resume !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <form
          className="flex flex-col gap-4"
          onSubmit={form.handleSubmit((values) =>
            mutation.mutate({ title: values.title.trim(), role_label: values.role_label.trim() }),
          )}
        >
          <DialogHeader>
            <DialogTitle>Duplicate “{resume?.title}”</DialogTitle>
            <DialogDescription>
              Copies all data and the template into a new version you can tailor. The original stays
              as it is.
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col gap-2">
            <Label htmlFor="dup-title">Title</Label>
            <Input
              id="dup-title"
              placeholder="Data Analyst at fintechs"
              autoFocus
              aria-invalid={errors.title ? true : undefined}
              {...form.register("title", { validate: (v) => v.trim() !== "" || "Required" })}
            />
            {errors.title && <p className="text-xs text-destructive">{errors.title.message}</p>}
          </div>

          <div className="flex flex-col gap-2">
            <Label htmlFor="dup-role">Role</Label>
            <Input
              id="dup-role"
              placeholder="Data Analyst"
              aria-invalid={errors.role_label ? true : undefined}
              {...form.register("role_label", { validate: (v) => v.trim() !== "" || "Required" })}
            />
            {errors.role_label && (
              <p className="text-xs text-destructive">{errors.role_label.message}</p>
            )}
          </div>

          <DialogFooter>
            <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Duplicating…" : "Duplicate"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
