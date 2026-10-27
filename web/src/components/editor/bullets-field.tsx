"use client";

import {
  ArrowDownIcon,
  ArrowUpIcon,
  EyeIcon,
  EyeOffIcon,
  PlusIcon,
  SparklesIcon,
  Trash2Icon,
} from "lucide-react";
import { createContext, useContext, useState } from "react";
import { useFieldArray, useFormContext, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { newId, type BulletForm, type ResumeForm } from "@/lib/resume-form";
import { cn } from "@/lib/utils";

import { AiEditorContext, AiPanel, type ItemPath } from "./ai-panel";
import { useFieldError } from "./fields";

/** The current template's one-line limit (meta.yaml `max_bullet_chars`, HLD §7.3). */
export const MaxBulletCharsContext = createContext<number | null>(null);

/** `[X%]` / `[X]`: a number the AI left for the user to fill in (HLD §7.3). */
export const PLACEHOLDER_RE = /\[X%?\]/;

type BulletsPath = `${"internships" | "projects" | "positions"}.${number}.bullets`;

export function BulletsField({ name }: { name: BulletsPath }) {
  const { control } = useFormContext<ResumeForm>();
  // keyName: our items already have an `id` field that must be saved as-is.
  const { fields, append, remove, move } = useFieldArray({ control, name, keyName: "key" });
  const aiAvailable = useContext(AiEditorContext) !== null;
  const [aiOpen, setAiOpen] = useState(false);
  const itemPath = name.slice(0, -".bullets".length) as ItemPath;

  return (
    <div className="flex flex-col gap-2">
      <span className="text-sm font-medium">Bullets</span>
      {fields.map((field, index) => (
        <BulletRow
          key={field.key}
          name={`${name}.${index}`}
          index={index}
          count={fields.length}
          onMove={move}
          onRemove={() => remove(index)}
        />
      ))}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() =>
            append({
              id: newId("b"),
              text: "",
              hidden: false,
              source: "manual",
            } satisfies BulletForm)
          }
        >
          <PlusIcon data-icon="inline-start" />
          Add bullet
        </Button>
        {aiAvailable && !aiOpen && (
          <Button type="button" variant="outline" size="sm" onClick={() => setAiOpen(true)}>
            <SparklesIcon data-icon="inline-start" />
            Write with AI
          </Button>
        )}
      </div>
      {aiOpen && (
        <AiPanel
          itemPath={itemPath}
          onClose={() => setAiOpen(false)}
          onAccept={(text) =>
            append({ id: newId("b"), text, hidden: false, source: "ai" } satisfies BulletForm)
          }
        />
      )}
    </div>
  );
}

function BulletRow({
  name,
  index,
  count,
  onMove,
  onRemove,
}: {
  name: `${BulletsPath}.${number}`;
  index: number;
  count: number;
  onMove: (from: number, to: number) => void;
  onRemove: () => void;
}) {
  const { register, setValue, control } = useFormContext<ResumeForm>();
  const maxChars = useContext(MaxBulletCharsContext);
  const text = useWatch({ control, name: `${name}.text` }) ?? "";
  const hidden = useWatch({ control, name: `${name}.hidden` }) ?? false;
  const error = useFieldError(`${name}.text`);
  const tooLong = maxChars !== null && text.length > maxChars;
  const needsNumber = PLACEHOLDER_RE.test(text);

  return (
    <div className="flex gap-2">
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <Textarea
          rows={2}
          aria-label={`Bullet ${index + 1}`}
          placeholder="Built X using Y, achieving Z"
          aria-invalid={error ? true : undefined}
          className={cn("min-h-0", hidden && "opacity-50")}
          {...register(`${name}.text`)}
        />
        <div className="flex justify-between gap-2 text-xs">
          {error ? (
            <span className="text-destructive">{error}</span>
          ) : needsNumber ? (
            <span className="text-amber-700">Replace [X%] / [X] with your real number</span>
          ) : (
            <span />
          )}
          <span
            className={cn("tabular-nums text-muted-foreground", tooLong && "text-amber-600")}
            title={tooLong ? "Longer than one line in this template" : undefined}
          >
            {hidden ? "hidden · " : ""}
            {text.length}
            {maxChars !== null && ` / ${maxChars}`}
          </span>
        </div>
      </div>
      <div className="flex flex-col">
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={hidden ? `Show bullet ${index + 1}` : `Hide bullet ${index + 1}`}
          title={hidden ? "Hidden from the PDF" : "Hide from the PDF (kept in your data)"}
          onClick={() => setValue(`${name}.hidden`, !hidden, { shouldDirty: true })}
        >
          {hidden ? <EyeOffIcon /> : <EyeIcon />}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Move bullet ${index + 1} up`}
          disabled={index === 0}
          onClick={() => onMove(index, index - 1)}
        >
          <ArrowUpIcon />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Move bullet ${index + 1} down`}
          disabled={index === count - 1}
          onClick={() => onMove(index, index + 1)}
        >
          <ArrowDownIcon />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Remove bullet ${index + 1}`}
          onClick={onRemove}
        >
          <Trash2Icon />
        </Button>
      </div>
    </div>
  );
}
