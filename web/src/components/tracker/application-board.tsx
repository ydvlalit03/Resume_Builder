"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PlusIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { listApplications, queryKeys, updateApplication } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

import { ApplicationDialog } from "./application-dialog";
import { ResponseRate } from "./response-rate";
import { daysAgo, STAGES, type Stage } from "./stages";

type Application = Schemas["ApplicationResponse"];

/**
 * Kanban board of job applications (T5.7). Drag a card to another column, or use the
 * stage menu on the card (keyboard users). Moves show at once and roll back on error.
 */
export function ApplicationBoard() {
  const queryClient = useQueryClient();
  const { data, error, isPending, isError, refetch } = useQuery({
    queryKey: queryKeys.applications,
    queryFn: listApplications,
  });
  const [editing, setEditing] = useState<Application | null>(null);
  const [adding, setAdding] = useState<Stage | null>(null);
  const [dragOver, setDragOver] = useState<Stage | null>(null);

  const move = useMutation({
    mutationFn: ({ id, stage }: { id: string; stage: Stage }) => updateApplication(id, { stage }),
    onMutate: async ({ id, stage }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.applications });
      const previous = queryClient.getQueryData<Application[]>(queryKeys.applications);
      queryClient.setQueryData<Application[]>(queryKeys.applications, (old) =>
        old?.map((a) => (a.id === id ? { ...a, stage } : a)),
      );
      return { previous };
    },
    onError: (err, _vars, context) => {
      queryClient.setQueryData(queryKeys.applications, context?.previous);
      toast.error(errorMessage(err));
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.applications });
      void queryClient.invalidateQueries({ queryKey: queryKeys.responseRates });
    },
  });

  const moveTo = (app: Application, stage: Stage) => {
    if (app.stage !== stage) move.mutate({ id: app.id, stage });
  };

  if (isPending) {
    return (
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {STAGES.map((s) => (
          <Skeleton key={s.value} className="h-48" />
        ))}
      </div>
    );
  }
  if (isError) {
    return (
      <div className="flex items-center justify-between rounded-lg border border-destructive/40 p-4 text-sm">
        <span className="text-destructive">{errorMessage(error)}</span>
        <Button variant="outline" size="sm" onClick={() => refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  return (
    <>
      <ResponseRate />
      <div className="flex items-center justify-between gap-4">
        <p className="text-sm text-muted-foreground">
          {data.length} application{data.length === 1 ? "" : "s"}
        </p>
        <Button onClick={() => setAdding("applied")}>
          <PlusIcon data-icon="inline-start" />
          Add application
        </Button>
      </div>

      <div className="-mx-4 overflow-x-auto px-4 pb-2">
        <div className="grid min-w-[960px] grid-cols-6 gap-3">
          {STAGES.map((stage) => {
            const cards = data.filter((a) => a.stage === stage.value);
            return (
              <section
                key={stage.value}
                aria-label={stage.label}
                data-stage={stage.value}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(stage.value);
                }}
                onDragLeave={() => setDragOver(null)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOver(null);
                  const app = data.find((a) => a.id === e.dataTransfer.getData("text/plain"));
                  if (app) moveTo(app, stage.value);
                }}
                className={cn(
                  "flex min-h-64 flex-col gap-2 rounded-lg bg-muted/50 p-2 transition-colors",
                  dragOver === stage.value && "bg-muted ring-2 ring-ring/40",
                )}
              >
                <h2 className="flex items-center justify-between px-1 text-xs font-medium">
                  {stage.label}
                  <span className="text-muted-foreground tabular-nums">{cards.length}</span>
                </h2>
                {cards.map((app) => (
                  <Card
                    key={app.id}
                    app={app}
                    onOpen={() => setEditing(app)}
                    onMove={(s) => moveTo(app, s)}
                  />
                ))}
                {stage.value === "saved" && cards.length === 0 && (
                  <p className="px-1 text-xs text-muted-foreground">Jobs you want to apply to.</p>
                )}
              </section>
            );
          })}
        </div>
      </div>

      <ApplicationDialog
        open={editing !== null || adding !== null}
        application={editing}
        initialStage={adding ?? "applied"}
        onClose={() => {
          setEditing(null);
          setAdding(null);
        }}
      />
    </>
  );
}

function Card({
  app,
  onOpen,
  onMove,
}: {
  app: Application;
  onOpen: () => void;
  onMove: (stage: Stage) => void;
}) {
  return (
    <article
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData("text/plain", app.id);
        e.dataTransfer.effectAllowed = "move";
      }}
      data-application={app.id}
      className="flex cursor-grab flex-col gap-1 rounded-md border bg-background p-2 text-sm shadow-xs active:cursor-grabbing"
    >
      <button type="button" className="text-left" onClick={onOpen}>
        <span className="block truncate font-medium">{app.company}</span>
        <span className="block truncate text-xs text-muted-foreground">{app.title}</span>
      </button>
      <div className="flex flex-wrap gap-x-2 text-[11px] text-muted-foreground">
        {app.resume_title && <span title="Resume version sent">{app.resume_title}</span>}
        {app.applied_at && <span>{daysAgo(app.applied_at)}</span>}
        {app.source && <span>{app.source}</span>}
      </div>
      <select
        aria-label={`Stage for ${app.company}`}
        value={app.stage}
        onChange={(e) => onMove(e.target.value as Stage)}
        className="mt-0.5 h-6 rounded border border-input bg-transparent px-1 text-xs"
      >
        {STAGES.map((s) => (
          <option key={s.value} value={s.value}>
            {s.label}
          </option>
        ))}
      </select>
    </article>
  );
}
