"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CopyIcon, FileTextIcon, Trash2Icon } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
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
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { deleteResume, getTimeToExport, listResumes, queryKeys } from "@/lib/api/queries";

import { CreateResumeDialog } from "./create-resume-dialog";
import { DuplicateResumeDialog } from "./duplicate-resume-dialog";

type ResumeSummary = Schemas["ResumeSummary"];

const updatedFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

export function ResumeList() {
  const { data, error, isPending, isError, refetch } = useQuery({
    queryKey: queryKeys.resumes,
    queryFn: listResumes,
  });
  const [toDelete, setToDelete] = useState<ResumeSummary | null>(null);
  const [toDuplicate, setToDuplicate] = useState<ResumeSummary | null>(null);
  const titles = new Map((data ?? []).map((r) => [r.id, r.title]));

  return (
    <section className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-4">
        <TailoringTime />
        <CreateResumeDialog />
      </div>

      {isPending ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-16" />
          <Skeleton className="h-16" />
        </div>
      ) : isError ? (
        <div className="flex items-center justify-between rounded-lg border border-destructive/40 p-4 text-sm">
          <span className="text-destructive">{errorMessage(error)}</span>
          <Button variant="outline" size="sm" onClick={() => refetch()}>
            Retry
          </Button>
        </div>
      ) : data.length === 0 ? (
        <p className="rounded-lg border border-dashed p-8 text-center text-sm text-muted-foreground">
          No resumes yet. Create one to start filling your data.
        </p>
      ) : (
        <ul className="divide-y rounded-lg border">
          {data.map((resume) => (
            <li key={resume.id} className="flex items-center gap-3 px-4 py-3">
              <FileTextIcon className="size-5 shrink-0 text-muted-foreground" />
              <Link href={`/resumes/${resume.id}`} className="min-w-0 flex-1 hover:underline">
                <span className="block truncate font-medium">{resume.title}</span>
                <span className="block truncate text-xs text-muted-foreground">
                  {resume.role_label} · {resume.template_id} · updated{" "}
                  {updatedFormat.format(new Date(resume.updated_at))}
                  {resume.duplicated_from && titles.has(resume.duplicated_from) && (
                    <> · copy of {titles.get(resume.duplicated_from)}</>
                  )}
                </span>
              </Link>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Duplicate ${resume.title}`}
                title="Duplicate for another role"
                onClick={() => setToDuplicate(resume)}
              >
                <CopyIcon />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`Delete ${resume.title}`}
                onClick={() => setToDelete(resume)}
              >
                <Trash2Icon />
              </Button>
            </li>
          ))}
        </ul>
      )}

      <DuplicateResumeDialog resume={toDuplicate} onClose={() => setToDuplicate(null)} />
      <DeleteResumeDialog resume={toDelete} onClose={() => setToDelete(null)} />
    </section>
  );
}

/** Gate M4: median minutes from Duplicate to the first export, against the 15 min target. */
function TailoringTime() {
  const { data } = useQuery({ queryKey: queryKeys.timeToExport, queryFn: getTimeToExport });
  if (!data || data.median_minutes == null) return <span />;
  const onTarget = data.median_minutes < data.target_minutes;
  return (
    <p className="text-xs text-muted-foreground" data-testid="tailoring-time">
      Tailoring time: median{" "}
      <span className={onTarget ? "font-medium text-emerald-700" : "font-medium text-amber-700"}>
        {data.median_minutes} min
      </span>{" "}
      over {data.exported} exported cop{data.exported === 1 ? "y" : "ies"} (target under{" "}
      {data.target_minutes} min)
    </p>
  );
}

function DeleteResumeDialog({
  resume,
  onClose,
}: {
  resume: ResumeSummary | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (id: string) => deleteResume(id),
    onSuccess: (_, id) => {
      // Drop the row now instead of waiting for the refetch, then sync with the server.
      queryClient.setQueryData<ResumeSummary[]>(queryKeys.resumes, (old) =>
        old?.filter((r) => r.id !== id),
      );
      queryClient.removeQueries({ queryKey: queryKeys.resume(id) });
      toast.success("Resume deleted");
      onClose();
    },
    onError: (error) => toast.error(errorMessage(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.resumes }),
  });

  return (
    <Dialog open={resume !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete “{resume?.title}”?</DialogTitle>
          <DialogDescription>
            This version disappears from your list. Other versions are not affected.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
          <Button
            variant="destructive"
            disabled={mutation.isPending}
            onClick={() => resume && mutation.mutate(resume.id)}
          >
            {mutation.isPending ? "Deleting…" : "Delete"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
