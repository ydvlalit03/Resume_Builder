"use client";

import { useMutation } from "@tanstack/react-query";
import {
  CheckIcon,
  CpuIcon,
  LoaderIcon,
  PencilIcon,
  RefreshCwIcon,
  ScissorsIcon,
  SparklesIcon,
  XIcon,
} from "lucide-react";
import { createContext, useContext, useState, type ReactNode } from "react";
import { useFormContext, useWatch } from "react-hook-form";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { generateBullets, sendBulletEvent, transformBullet } from "@/lib/api/queries";
import type { ResumeForm } from "@/lib/resume-form";

/** What the AI panel needs from the editor: which resume, and a way to save it first. */
export const AiEditorContext = createContext<{
  resumeId: string;
  flush: () => Promise<boolean>;
} | null>(null);

export type ItemPath = `${"internships" | "projects" | "positions"}.${number}`;

type Proposal = Schemas["BulletProposal"];
type Transform = Schemas["TransformRequest"]["action"];
type InputType = "text" | "github" | "qa";

type Card = {
  key: string;
  generationId: string;
  index: number;
  proposal: Proposal;
  draft: string | null; // non-null while editing
  busy: Transform | null;
};

const INPUT_TYPES: { value: InputType; label: string }[] = [
  { value: "text", label: "Describe it" },
  { value: "github", label: "GitHub repo" },
  { value: "qa", label: "Answer questions" },
];

const WARNING_LABELS: Record<Proposal["warnings"][number], string> = {
  too_long: "Longer than one line",
  weak_verb: "Weak opening verb",
};

/**
 * AI bullets for one project, internship or position (F4, HLD §7.3). Proposals are never
 * saved by the AI endpoints: accepting one adds it to the form, and autosave writes it
 * through the normal `PUT /resumes/{id}/data`. Every decision is sent to `/ai/events`,
 * which is where the acceptance rate (gate M3) comes from.
 */
export function AiPanel({
  itemPath,
  onAccept,
  onClose,
}: {
  itemPath: ItemPath;
  onAccept: (text: string) => void;
  onClose: () => void;
}) {
  const ai = useContext(AiEditorContext);
  const { control, getValues } = useFormContext<ResumeForm>();
  const itemId = useWatch({ control, name: `${itemPath}.id` });
  const [section, index] = itemPath.split(".") as [string, string];
  const repo = section === "projects" ? getValues(`projects.${Number(index)}.repo`) : "";

  const [inputType, setInputType] = useState<InputType>(repo ? "github" : "text");
  const [text, setText] = useState("");
  const [github, setGithub] = useState({ url: repo, notes: "" });
  const [qa, setQa] = useState({ what: "", tech: "", result: "", numbers: "" });
  const [cards, setCards] = useState<Card[]>([]);

  const input = ((): Schemas["BulletsRequest"]["input"] | null => {
    if (inputType === "text") return text.trim().length >= 10 ? { type: "text", text } : null;
    if (inputType === "github") {
      return github.url.trim()
        ? { type: "github", url: github.url, notes: github.notes.trim() || null }
        : null;
    }
    return qa.what.trim().length >= 5 ? { type: "qa", ...qa } : null;
  })();

  const generate = useMutation({
    mutationFn: async (body: Schemas["BulletsRequest"]["input"]) => {
      // The backend reads the item from the saved resume, so a new item must be saved first.
      if (!(await ai?.flush())) {
        throw new Error("Fix the highlighted fields first, so this item can be saved.");
      }
      return generateBullets({ resume_id: ai!.resumeId, item_id: itemId, input: body });
    },
    onSuccess: (res) =>
      setCards(
        res.bullets.map((proposal, i) => ({
          key: `${res.generation_id}:${i}`,
          generationId: res.generation_id,
          index: i,
          proposal,
          draft: null,
          busy: null,
        })),
      ),
  });

  if (!ai) return null;

  const update = (key: string, patch: Partial<Card>) =>
    setCards((cs) => cs.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  const drop = (key: string) => setCards((cs) => cs.filter((c) => c.key !== key));

  function record(card: Card, action: Schemas["BulletEventRequest"]["action"], final?: string) {
    // Metrics only: never block or fail the editor because an event did not arrive.
    sendBulletEvent({
      generation_id: card.generationId,
      bullet_index: card.index,
      action,
      final_text: final ?? null,
    }).catch(() => undefined);
  }

  function accept(card: Card) {
    const final = card.draft ?? card.proposal.text;
    if (!final.trim()) return;
    onAccept(final.trim());
    record(card, final === card.proposal.text ? "accepted" : "edited", final);
    drop(card.key);
  }

  function discard(card: Card) {
    record(card, "discarded");
    drop(card.key);
  }

  async function transform(card: Card, action: Transform) {
    update(card.key, { busy: action });
    try {
      const res = await transformBullet({
        generation_id: card.generationId,
        resume_id: ai!.resumeId,
        item_id: itemId,
        bullet_text: card.proposal.text,
        action,
      });
      // "Regenerate" rejects this bullet. "Shorter" / "more technical" refine it, and the
      // refined bullet is judged on its own generation.
      if (action === "regenerate") record(card, "regenerated");
      update(card.key, {
        key: `${res.generation_id}:0`,
        generationId: res.generation_id,
        index: 0,
        proposal: res.bullet,
        draft: null,
        busy: null,
      });
    } catch (error) {
      update(card.key, { busy: null });
      toast.error("AI could not rewrite this bullet", { description: errorMessage(error) });
    }
  }

  return (
    <section
      aria-label="AI bullets"
      className="flex flex-col gap-3 rounded-lg border border-dashed bg-muted/30 p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 text-sm font-medium">
          <SparklesIcon className="size-4" />
          Write bullets with AI
        </span>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label="Close AI"
          onClick={onClose}
        >
          <XIcon />
        </Button>
      </div>

      <div role="radiogroup" aria-label="What to write from" className="flex flex-wrap gap-1">
        {INPUT_TYPES.map((t) => (
          <Button
            key={t.value}
            type="button"
            role="radio"
            aria-checked={inputType === t.value}
            size="xs"
            variant={inputType === t.value ? "secondary" : "ghost"}
            onClick={() => setInputType(t.value)}
          >
            {t.label}
          </Button>
        ))}
      </div>

      {inputType === "text" && (
        <Field label="What did you do? Plain words are fine.">
          <Textarea
            rows={3}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Built a RAG chatbot for sports queries using LangChain and Pathway"
          />
        </Field>
      )}
      {inputType === "github" && (
        <>
          <Field label="Repository URL">
            <Input
              value={github.url}
              onChange={(e) => setGithub({ ...github, url: e.target.value })}
              placeholder="https://github.com/you/project"
            />
          </Field>
          <Field label="Anything the repo does not show? (optional)">
            <Input
              value={github.notes}
              onChange={(e) => setGithub({ ...github, notes: e.target.value })}
              placeholder="My part, who used it, results"
            />
          </Field>
        </>
      )}
      {inputType === "qa" && (
        <div className="grid gap-2 sm:grid-cols-2">
          <Field label="What did you build?">
            <Input value={qa.what} onChange={(e) => setQa({ ...qa, what: e.target.value })} />
          </Field>
          <Field label="Which tools and languages?">
            <Input value={qa.tech} onChange={(e) => setQa({ ...qa, tech: e.target.value })} />
          </Field>
          <Field label="What happened because of it?">
            <Input value={qa.result} onChange={(e) => setQa({ ...qa, result: e.target.value })} />
          </Field>
          <Field label="Any numbers? (users, speed, size)">
            <Input value={qa.numbers} onChange={(e) => setQa({ ...qa, numbers: e.target.value })} />
          </Field>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          disabled={!input || generate.isPending}
          onClick={() => input && generate.mutate(input)}
        >
          {generate.isPending ? (
            <LoaderIcon data-icon="inline-start" className="animate-spin" />
          ) : (
            <SparklesIcon data-icon="inline-start" />
          )}
          {cards.length ? "Write 3 new bullets" : "Write 3 bullets"}
        </Button>
        {generate.isError && (
          <span role="alert" className="text-xs text-destructive">
            {errorMessage(generate.error)}
          </span>
        )}
      </div>

      {cards.length > 0 && (
        <ol className="flex flex-col gap-2" aria-label="AI proposals">
          {cards.map((card) => (
            <ProposalCard
              key={card.key}
              card={card}
              onAccept={() => accept(card)}
              onDiscard={() => discard(card)}
              onEdit={(draft) => update(card.key, { draft })}
              onTransform={(action) => void transform(card, action)}
            />
          ))}
        </ol>
      )}
    </section>
  );
}

function ProposalCard({
  card,
  onAccept,
  onDiscard,
  onEdit,
  onTransform,
}: {
  card: Card;
  onAccept: () => void;
  onDiscard: () => void;
  onEdit: (draft: string | null) => void;
  onTransform: (action: Transform) => void;
}) {
  const { proposal, draft, busy } = card;
  const fixed = proposal.violations_fixed;
  const disabled = busy !== null;

  return (
    <li className="flex flex-col gap-2 rounded-md border bg-background p-2.5" data-proposal>
      {draft === null ? (
        <p className="text-sm leading-relaxed">
          <Highlighted text={proposal.text} spans={proposal.placeholders} />
        </p>
      ) : (
        <Textarea
          rows={2}
          aria-label="Edit proposal"
          value={draft}
          onChange={(e) => onEdit(e.target.value)}
          autoFocus
        />
      )}

      {(proposal.warnings.length > 0 || fixed.length > 0) && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
          {proposal.warnings.map((w) => (
            <Badge key={w} variant="outline" className="border-amber-500/50 text-amber-700">
              {WARNING_LABELS[w]}
            </Badge>
          ))}
          {fixed.length > 0 && (
            <span title="The AI used facts you did not give. They were taken out.">
              Fact check: {fixed.map(describeFix).join(" · ")}
            </span>
          )}
        </div>
      )}

      <div className="flex flex-wrap gap-1">
        <Button type="button" size="xs" onClick={onAccept} disabled={disabled}>
          <CheckIcon data-icon="inline-start" />
          {draft === null ? "Accept" : "Accept edit"}
        </Button>
        {draft === null ? (
          <Button
            type="button"
            size="xs"
            variant="outline"
            onClick={() => onEdit(proposal.text)}
            disabled={disabled}
          >
            <PencilIcon data-icon="inline-start" />
            Edit
          </Button>
        ) : (
          <Button type="button" size="xs" variant="ghost" onClick={() => onEdit(null)}>
            Cancel edit
          </Button>
        )}
        <TransformButton
          action="regenerate"
          busy={busy}
          onClick={onTransform}
          icon={<RefreshCwIcon />}
        >
          Regenerate
        </TransformButton>
        <TransformButton action="shorter" busy={busy} onClick={onTransform} icon={<ScissorsIcon />}>
          Shorter
        </TransformButton>
        <TransformButton
          action="more_technical"
          busy={busy}
          onClick={onTransform}
          icon={<CpuIcon />}
        >
          More technical
        </TransformButton>
        <Button
          type="button"
          size="xs"
          variant="ghost"
          onClick={onDiscard}
          disabled={disabled}
          className="ml-auto"
        >
          <XIcon data-icon="inline-start" />
          Discard
        </Button>
      </div>
    </li>
  );
}

function TransformButton({
  action,
  busy,
  onClick,
  icon,
  children,
}: {
  action: Transform;
  busy: Transform | null;
  onClick: (action: Transform) => void;
  icon: ReactNode;
  children: ReactNode;
}) {
  return (
    <Button
      type="button"
      size="xs"
      variant="outline"
      disabled={busy !== null}
      onClick={() => onClick(action)}
    >
      {busy === action ? <LoaderIcon data-icon="inline-start" className="animate-spin" /> : icon}
      {children}
    </Button>
  );
}

/** The bullet with `[X%]` / `[X]` marked: the numbers the user still has to fill in. */
export function Highlighted({ text, spans }: { text: string; spans: Proposal["placeholders"] }) {
  const parts: ReactNode[] = [];
  let at = 0;
  for (const { start, end } of spans) {
    parts.push(text.slice(at, start));
    parts.push(
      <mark
        key={start}
        title="Replace with your real number"
        className="rounded bg-amber-200/70 px-0.5 text-foreground dark:bg-amber-500/30"
      >
        {text.slice(start, end)}
      </mark>,
    );
    at = end;
  }
  parts.push(text.slice(at));
  return <>{parts}</>;
}

function describeFix(v: Proposal["violations_fixed"][number]): string {
  return v.kind === "number" ? `${v.term} → placeholder` : `removed ${v.term}`;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  // A wrapping <label> ties the text to the control without inventing ids.
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs text-muted-foreground">{label}</span>
      {children}
    </label>
  );
}
