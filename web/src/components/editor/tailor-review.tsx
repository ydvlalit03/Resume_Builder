"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckIcon, LoaderIcon, PencilIcon, WandSparklesIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useContext, useMemo, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { applyTailor, queryKeys, tailorResume } from "@/lib/api/queries";
import { cn } from "@/lib/utils";
import { wordDiff } from "@/lib/word-diff";

import { AiEditorContext } from "./ai-panel";

type Proposal = Schemas["TailorProposalResponse"];
type Edit = Proposal["edits"][number];

const WARNINGS: Record<string, string> = {
  too_long: "Longer than this template's bullet limit.",
  weak_verb: "Does not open with a strong action verb.",
  dropped_number: "Drops a number the original had.",
};

/** An edit worth a second look starts unticked: the user opts in, not out. */
export function needsLook(edit: Edit): boolean {
  return (
    edit.warnings.length > 0 || edit.violations_fixed.length > 0 || edit.skills_lost.length > 0
  );
}

/**
 * Suggested edits for one job (T5.2), reviewed one by one, then saved as a new version
 * (T5.3). The open resume never changes; the original stays as it is.
 */
export function TailorPanel({
  jd,
  proposal,
  onProposal,
}: {
  jd: string;
  proposal: Proposal | null;
  onProposal: (p: Proposal | null) => void;
}) {
  const ai = useContext(AiEditorContext);
  const resumeId = ai?.resumeId ?? "none";

  const suggest = useMutation({
    mutationFn: async () => {
      if (ai && !(await ai.flush())) throw new Error("Fix the highlighted fields first.");
      return tailorResume({ resume_id: resumeId, jd_text: jd });
    },
    onSuccess: onProposal,
  });

  return (
    <section aria-label="Tailor" className="flex flex-col gap-3 border-t pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant={proposal ? "outline" : "default"}
          disabled={jd.trim().length < 50 || suggest.isPending}
          onClick={() => suggest.mutate()}
        >
          {suggest.isPending ? (
            <LoaderIcon data-icon="inline-start" className="animate-spin" />
          ) : (
            <WandSparklesIcon data-icon="inline-start" />
          )}
          {proposal ? "Suggest again" : "Suggest edits for this job"}
        </Button>
        <span className="text-xs text-muted-foreground">
          Rewords your own lines for this job. Never adds skills or numbers you do not have.
        </span>
        {suggest.isError && (
          <span role="alert" className="text-xs text-destructive">
            {errorMessage(suggest.error)}
          </span>
        )}
      </div>
      {proposal && proposal.resume_id === resumeId && (
        <TailorReview key={proposal.id} proposal={proposal} onDone={() => onProposal(null)} />
      )}
    </section>
  );
}

function TailorReview({ proposal, onDone }: { proposal: Proposal; onDone: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const source = queryClient.getQueryData<Schemas["ResumeResponse"]>(
    queryKeys.resume(proposal.resume_id),
  );
  const [accepted, setAccepted] = useState<Set<string>>(
    () => new Set(proposal.edits.filter((e) => !needsLook(e)).map((e) => e.edit_id)),
  );
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [title, setTitle] = useState("");

  const toggle = (id: string, on: boolean) =>
    setAccepted((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  const apply = useMutation({
    mutationFn: () =>
      applyTailor(proposal.id, {
        // In proposal order, so the server applies them as listed.
        accepted_edit_ids: proposal.edits.map((e) => e.edit_id).filter((id) => accepted.has(id)),
        edited: Object.fromEntries(
          Object.entries(edited).filter(([id, text]) => {
            const edit = proposal.edits.find((e) => e.edit_id === id);
            return accepted.has(id) && edit && text.trim() !== edit.after;
          }),
        ),
        title: title.trim() || null,
      }),
    onSuccess: (result) => {
      const skipped = result.skipped.length;
      toast.success(
        `Created “${result.resume.title}” with ${result.applied.length} edit` +
          (result.applied.length === 1 ? "" : "s") +
          (skipped ? `; ${skipped} skipped because those lines changed` : ""),
      );
      void queryClient.invalidateQueries({ queryKey: queryKeys.resumes });
      onDone();
      router.push(`/resumes/${result.resume.id}`);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  if (proposal.status === "applied") {
    return <p className="text-sm text-muted-foreground">These suggestions were already applied.</p>;
  }

  return (
    <div className="flex flex-col gap-3" data-testid="tailor-review">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="text-sm font-medium">Suggested edits ({proposal.edits.length})</h3>
        <span className="text-xs text-muted-foreground" data-testid="tailor-score">
          Tech-skill match {proposal.score_before} → {proposal.score_after} if you accept all
        </span>
      </div>
      {proposal.note && <p className="text-xs text-muted-foreground">{proposal.note}</p>}

      <ul className="flex flex-col gap-2" aria-label="Suggested edits">
        {proposal.edits.map((edit) => (
          <EditCard
            key={edit.edit_id}
            edit={edit}
            accepted={accepted.has(edit.edit_id)}
            onAccept={(on) => toggle(edit.edit_id, on)}
            text={edited[edit.edit_id]}
            onText={(text) => setEdited((prev) => ({ ...prev, [edit.edit_id]: text }))}
          />
        ))}
      </ul>

      {proposal.edits.length > 0 && (
        <div className="flex flex-col gap-2 rounded-md border bg-muted/40 p-3">
          <Label htmlFor="tailor-title">New version name</Label>
          <Input
            id="tailor-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={source ? `${source.title} (tailored)` : "Default: <title> (tailored)"}
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              disabled={accepted.size === 0 || apply.isPending}
              onClick={() => apply.mutate()}
            >
              {apply.isPending ? (
                <LoaderIcon data-icon="inline-start" className="animate-spin" />
              ) : (
                <CheckIcon data-icon="inline-start" />
              )}
              Create tailored version ({accepted.size})
            </Button>
            <span className="text-xs text-muted-foreground">
              Saved as a new version. This one stays as it is.
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

function EditCard({
  edit,
  accepted,
  onAccept,
  text,
  onText,
}: {
  edit: Edit;
  accepted: boolean;
  onAccept: (on: boolean) => void;
  text: string | undefined;
  onText: (text: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const isText = typeof edit.after === "string";
  const after = isText ? (text ?? (edit.after as string)) : null;

  return (
    <li
      aria-label={`${edit.edit_id}: ${edit.where}`}
      className={cn(
        "flex gap-3 rounded-md border bg-background px-3 py-2 text-sm",
        !accepted && "opacity-70",
      )}
    >
      <Checkbox
        aria-label={`Accept ${edit.edit_id}`}
        checked={accepted}
        onCheckedChange={(on) => onAccept(on)}
        className="mt-0.5"
      />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-muted-foreground">{edit.where}</span>
          {edit.skills_gained.map((s) => (
            <Badge key={s} variant="secondary" className="text-emerald-700">
              + shows {s}
            </Badge>
          ))}
          {edit.skills_lost.map((s) => (
            <Badge key={s} variant="outline" className="text-destructive">
              − no longer shows {s}
            </Badge>
          ))}
          {isText && (
            <Button
              type="button"
              size="xs"
              variant="ghost"
              className="ml-auto"
              onClick={() => setEditing((v) => !v)}
            >
              <PencilIcon data-icon="inline-start" />
              {editing ? "Done" : "Edit"}
            </Button>
          )}
        </div>

        {isText ? (
          editing ? (
            <Textarea
              aria-label={`Text for ${edit.edit_id}`}
              rows={3}
              value={after ?? ""}
              onChange={(e) => onText(e.target.value)}
            />
          ) : (
            <TextDiff before={edit.before as string} after={after ?? ""} />
          )
        ) : (
          <SkillsDiff before={edit.before as string[]} after={edit.after as string[]} />
        )}

        {edit.reason && <p className="text-xs text-muted-foreground">Why: {edit.reason}</p>}
        <Notes edit={edit} />
      </div>
    </li>
  );
}

function TextDiff({ before, after }: { before: string; after: string }) {
  const parts = useMemo(() => wordDiff(before, after), [before, after]);
  return (
    <p className="leading-relaxed" data-testid="edit-diff">
      {parts.map((p, i) =>
        p.kind === "same" ? (
          <span key={i}>{p.text}</span>
        ) : p.kind === "del" ? (
          <del key={i} className="bg-destructive/10 text-destructive">
            {p.text}
          </del>
        ) : (
          <ins key={i} className="bg-emerald-500/15 text-emerald-800 no-underline">
            {p.text}
          </ins>
        ),
      )}
    </p>
  );
}

function SkillsDiff({ before, after }: { before: string[]; after: string[] }) {
  return (
    <div className="flex flex-col gap-0.5 text-xs">
      <p className="text-muted-foreground line-through">{before.join(", ")}</p>
      <p>
        {after.map((s, i) => (
          <span key={s} className={cn(before.indexOf(s) > i && "font-semibold text-emerald-800")}>
            {s}
            {i < after.length - 1 ? ", " : ""}
          </span>
        ))}
      </p>
    </div>
  );
}

function Notes({ edit }: { edit: Edit }) {
  const notes = [
    ...edit.violations_fixed.map((v) =>
      v.kind === "tech"
        ? `Fact check removed “${v.term}”: that entry never mentions it.`
        : `Fact check replaced “${v.term}” with a placeholder: that number is not in your resume.`,
    ),
    ...edit.warnings.map((w) => WARNINGS[w] ?? w),
    ...(edit.placeholders.length > 0 ? ["Fill in each [X] before you export."] : []),
  ];
  if (notes.length === 0) return null;
  return (
    <ul className="flex flex-col gap-0.5 text-xs text-amber-700">
      {notes.map((n) => (
        <li key={n}>{n}</li>
      ))}
    </ul>
  );
}
