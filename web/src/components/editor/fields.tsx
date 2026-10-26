"use client";

import { ArrowDownIcon, ArrowUpIcon, Trash2Icon } from "lucide-react";
import { useId, type ReactNode } from "react";
import { get, useFormContext, type FieldPath } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { ResumeForm } from "@/lib/resume-form";
import { cn } from "@/lib/utils";

type Name = FieldPath<ResumeForm>;

/** The server's message for a field, from the last failed save. */
export function useFieldError(name: string): string | undefined {
  const { formState } = useFormContext<ResumeForm>();
  const error: { message?: string } | undefined = get(formState.errors, name);
  return error?.message;
}

export function FieldShell({
  label,
  htmlFor,
  error,
  hint,
  className,
  children,
}: {
  label: string;
  htmlFor: string;
  error?: string;
  hint?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      <Label htmlFor={htmlFor}>{label}</Label>
      {children}
      {error ? (
        <p className="text-xs text-destructive">{error}</p>
      ) : hint ? (
        <p className="text-xs text-muted-foreground">{hint}</p>
      ) : null}
    </div>
  );
}

export function TextField({
  name,
  label,
  placeholder,
  hint,
  type = "text",
  className,
}: {
  name: Name;
  label: string;
  placeholder?: string;
  hint?: ReactNode;
  type?: "text" | "email" | "tel" | "url";
  className?: string;
}) {
  const id = useId();
  const { register } = useFormContext<ResumeForm>();
  const error = useFieldError(name);
  return (
    <FieldShell label={label} htmlFor={id} error={error} hint={hint} className={className}>
      <Input
        id={id}
        type={type}
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        {...register(name)}
      />
    </FieldShell>
  );
}

export function TextAreaField({
  name,
  label,
  placeholder,
  hint,
  rows = 3,
}: {
  name: Name;
  label: string;
  placeholder?: string;
  hint?: ReactNode;
  rows?: number;
}) {
  const id = useId();
  const { register } = useFormContext<ResumeForm>();
  const error = useFieldError(name);
  return (
    <FieldShell label={label} htmlFor={id} error={error} hint={hint}>
      <Textarea
        id={id}
        rows={rows}
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        {...register(name)}
      />
    </FieldShell>
  );
}

/** One entry of a list section, with reorder and remove controls. */
export function ItemCard({
  title,
  index,
  count,
  onMove,
  onRemove,
  error,
  children,
}: {
  title: string;
  index: number;
  count: number;
  onMove: (from: number, to: number) => void;
  onRemove: () => void;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div
      className={cn(
        "flex flex-col gap-3 rounded-lg border bg-card p-3",
        error && "border-destructive/50",
      )}
    >
      <div className="flex items-center gap-1">
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{title}</span>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Move ${title} up`}
          disabled={index === 0}
          onClick={() => onMove(index, index - 1)}
        >
          <ArrowUpIcon />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Move ${title} down`}
          disabled={index === count - 1}
          onClick={() => onMove(index, index + 1)}
        >
          <ArrowDownIcon />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Remove ${title}`}
          onClick={onRemove}
        >
          <Trash2Icon />
        </Button>
      </div>
      {error && <p className="text-xs text-destructive">{error}</p>}
      {children}
    </div>
  );
}

export function SectionHeader({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <h2 className="text-base font-semibold">{title}</h2>
        {description && <p className="text-xs text-muted-foreground">{description}</p>}
      </div>
      {action}
    </div>
  );
}

export function EmptyList({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
      {children}
    </p>
  );
}
