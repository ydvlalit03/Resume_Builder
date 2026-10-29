"use client";

import { ArrowDownIcon, ArrowUpIcon, EyeIcon, EyeOffIcon, GripVerticalIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useFormContext, useWatch } from "react-hook-form";

import { Button } from "@/components/ui/button";
import type { ResumeForm } from "@/lib/resume-form";
import { cn } from "@/lib/utils";

import { SectionHeader } from "./fields";

/** Same list and default order as the backend (resume_schema.DEFAULT_SECTION_ORDER). */
export const SECTION_LABELS: Record<string, string> = {
  education: "Education",
  internships: "Internships",
  projects: "Projects",
  skills: "Skills",
  positions: "Positions of responsibility",
  achievements: "Achievements",
  interests: "Interests",
};
const DEFAULT_ORDER = Object.keys(SECTION_LABELS);

/** layout.order as the PDF uses it: unknown names dropped, missing sections appended. */
export function effectiveOrder(order: string[]): string[] {
  const seen: string[] = [];
  for (const name of [...order, ...DEFAULT_ORDER]) {
    if (name in SECTION_LABELS && !seen.includes(name)) seen.push(name);
  }
  return seen;
}

/**
 * Section order and visibility for this version (F8). Hidden sections keep their data, so
 * one version can drop "Positions" for a role while another keeps it.
 */
export function LayoutSection() {
  const { control, setValue } = useFormContext<ResumeForm>();
  const layout = useWatch({ control, name: "layout" }) ?? { order: [], hidden: [] };
  const order = effectiveOrder(layout.order ?? []);
  const hidden = new Set(layout.hidden ?? []);
  const [dragging, setDragging] = useState<number | null>(null);

  const save = (next: { order?: string[]; hidden?: string[] }) =>
    setValue(
      "layout",
      { order: next.order ?? order, hidden: next.hidden ?? [...hidden] },
      { shouldDirty: true },
    );

  const move = (from: number, to: number) => {
    if (to < 0 || to >= order.length || from === to) return;
    const next = [...order];
    const [name] = next.splice(from, 1);
    next.splice(to, 0, name);
    save({ order: next });
  };

  const toggle = (name: string) => {
    const next = new Set(hidden);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    save({ hidden: [...next] });
  };

  return (
    <div className="flex flex-col gap-4">
      <SectionHeader
        title="Layout"
        description="Drag to change the order of sections in the PDF. Hidden sections keep their data."
      />

      <Row
        label="Summary"
        note="Always first when shown"
        hidden={hidden.has("summary")}
        onToggle={() => toggle("summary")}
      />

      <ol className="flex flex-col gap-1.5" aria-label="Section order">
        {order.map((name, index) => (
          <li
            key={name}
            draggable
            onDragStart={(e) => {
              setDragging(index);
              e.dataTransfer.effectAllowed = "move";
            }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (dragging !== null) move(dragging, index);
              setDragging(null);
            }}
            onDragEnd={() => setDragging(null)}
            data-section={name}
            className={cn(dragging === index && "opacity-50")}
          >
            <Row
              label={SECTION_LABELS[name]}
              hidden={hidden.has(name)}
              onToggle={() => toggle(name)}
              draggable
              actions={
                <>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Move ${SECTION_LABELS[name]} up`}
                    disabled={index === 0}
                    onClick={() => move(index, index - 1)}
                  >
                    <ArrowUpIcon />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Move ${SECTION_LABELS[name]} down`}
                    disabled={index === order.length - 1}
                    onClick={() => move(index, index + 1)}
                  >
                    <ArrowDownIcon />
                  </Button>
                </>
              }
            />
          </li>
        ))}
      </ol>
    </div>
  );
}

function Row({
  label,
  note,
  hidden,
  onToggle,
  draggable = false,
  actions,
}: {
  label: string;
  note?: string;
  hidden: boolean;
  onToggle: () => void;
  draggable?: boolean;
  actions?: ReactNode;
}) {
  return (
    <div
      className={cn(
        "flex items-center gap-2 rounded-lg border bg-background px-3 py-2",
        draggable && "cursor-grab active:cursor-grabbing",
      )}
    >
      {draggable ? (
        <GripVerticalIcon className="size-4 text-muted-foreground" aria-hidden />
      ) : (
        <span className="size-4" />
      )}
      <span className={cn("flex-1 text-sm", hidden && "text-muted-foreground line-through")}>
        {label}
        {note && <span className="ml-2 text-xs text-muted-foreground">{note}</span>}
      </span>
      {actions}
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label={hidden ? `Show ${label}` : `Hide ${label}`}
        aria-pressed={hidden}
        title={hidden ? "Hidden from the PDF (data kept)" : "Shown in the PDF"}
        onClick={onToggle}
      >
        {hidden ? <EyeOffIcon /> : <EyeIcon />}
      </Button>
    </div>
  );
}
