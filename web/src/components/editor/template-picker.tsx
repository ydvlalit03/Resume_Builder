"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckIcon, LayoutTemplateIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { listTemplates, queryKeys, updateResumeMeta } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

type Template = Schemas["TemplateSummary"];

export function AtsBadge({ ats }: { ats: Template["ats"] }) {
  return ats === "safe" ? (
    <Badge className="bg-emerald-600 text-white">ATS safe</Badge>
  ) : (
    <Badge className="bg-amber-500 text-white">Not optimised for ATS</Badge>
  );
}

/**
 * Switching template is only a metadata PATCH (F3): the data is untouched, so nothing is
 * re-entered, and the data's `version` (the autosave lock) does not change.
 */
export function TemplatePicker({
  resumeId,
  templateId,
  onChanged,
}: {
  resumeId: string;
  templateId: string;
  onChanged: (templateId: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const queryClient = useQueryClient();
  const templates = useQuery({ queryKey: queryKeys.templates, queryFn: listTemplates });
  const current = templates.data?.find((t) => t.id === templateId);

  const mutation = useMutation({
    mutationFn: (id: string) => updateResumeMeta(resumeId, { template_id: id }),
    onSuccess: (updated) => {
      queryClient.setQueryData(queryKeys.resume(resumeId), updated);
      void queryClient.invalidateQueries({ queryKey: queryKeys.resumes, exact: true });
      onChanged(updated.template_id);
      setOpen(false);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button variant="outline" size="sm" />}>
        <LayoutTemplateIcon data-icon="inline-start" />
        <span className="max-w-40 truncate">{current?.name ?? templateId}</span>
        {current && current.ats !== "safe" && (
          <span className="size-2 rounded-full bg-amber-500" aria-label="Not optimised for ATS" />
        )}
      </DialogTrigger>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Choose a template</DialogTitle>
          <DialogDescription>
            Your data stays the same; only the design changes. ATS-safe templates are single column
            with plain, selectable text.
          </DialogDescription>
        </DialogHeader>
        {templates.isPending ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <Skeleton className="h-28" />
            <Skeleton className="h-28" />
          </div>
        ) : templates.isError ? (
          <p className="text-sm text-destructive">{errorMessage(templates.error)}</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2" role="radiogroup" aria-label="Templates">
            {templates.data.map((t) => {
              const selected = t.id === templateId;
              return (
                <button
                  key={t.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={mutation.isPending}
                  onClick={() => (selected ? setOpen(false) : mutation.mutate(t.id))}
                  className={cn(
                    "flex flex-col gap-2 rounded-lg border p-3 text-left transition-colors hover:bg-muted disabled:opacity-60",
                    selected && "border-primary ring-2 ring-primary/30",
                  )}
                >
                  <span className="flex items-center gap-2">
                    <span className="flex-1 font-medium">{t.name}</span>
                    {selected && <CheckIcon className="size-4" />}
                  </span>
                  <AtsBadge ats={t.ats} />
                  {t.description && (
                    <span className="text-xs text-muted-foreground">{t.description}</span>
                  )}
                  <span className="text-xs text-muted-foreground">
                    v{t.version} · bullets fit one line up to {t.max_bullet_chars} chars
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
