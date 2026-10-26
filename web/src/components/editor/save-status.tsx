"use client";

import { AlertTriangleIcon, CheckIcon, CloudOffIcon, LoaderIcon, PencilIcon } from "lucide-react";

import { cn } from "@/lib/utils";

import type { SaveStatus } from "./use-autosave";

const LABELS: Record<SaveStatus, string> = {
  saved: "Saved",
  pending: "Unsaved changes",
  saving: "Saving…",
  invalid: "Not saved: fix the highlighted fields",
  conflict: "Not saved: changed elsewhere",
  error: "Not saved: offline?",
};

export function SaveStatusBadge({
  status,
  issueCount,
  onRetry,
}: {
  status: SaveStatus;
  issueCount: number;
  onRetry: () => void;
}) {
  const Icon = {
    saved: CheckIcon,
    pending: PencilIcon,
    saving: LoaderIcon,
    invalid: AlertTriangleIcon,
    conflict: AlertTriangleIcon,
    error: CloudOffIcon,
  }[status];
  const bad = status === "invalid" || status === "conflict" || status === "error";
  const label =
    status === "invalid" && issueCount > 0
      ? `Not saved: ${issueCount} field${issueCount === 1 ? "" : "s"} to fix`
      : LABELS[status];

  return (
    <span
      role="status"
      aria-live="polite"
      data-save-status={status}
      className={cn(
        "inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground",
        bad && "text-destructive",
      )}
    >
      <Icon className={cn("size-3.5", status === "saving" && "animate-spin")} />
      {label}
      {status === "error" && (
        <button type="button" className="underline underline-offset-2" onClick={onRetry}>
          Retry
        </button>
      )}
    </span>
  );
}
