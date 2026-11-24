import type { Schemas } from "@/lib/api/client";

export type Stage = Schemas["ApplicationResponse"]["stage"];

/** Board columns, left to right (backend: app/domain/applications.py). */
export const STAGES: { value: Stage; label: string }[] = [
  { value: "saved", label: "Saved" },
  { value: "applied", label: "Applied" },
  { value: "oa", label: "Online test" },
  { value: "interview", label: "Interview" },
  { value: "offer", label: "Offer" },
  { value: "rejected", label: "Rejected" },
];

export const stageLabel = (stage: Stage) => STAGES.find((s) => s.value === stage)?.label ?? stage;

/** "today", "1 day ago", "12 days ago". */
export function daysAgo(iso: string, now = new Date()): string {
  const days = Math.floor((now.getTime() - new Date(iso).getTime()) / 86_400_000);
  if (days <= 0) return "today";
  return days === 1 ? "1 day ago" : `${days} days ago`;
}

/** <input type="date"> value <-> ISO timestamp at local noon (no off-by-one across zones). */
export const dateInputValue = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString("en-CA") : "";
export const isoFromDateInput = (value: string) =>
  value ? new Date(`${value}T12:00:00`).toISOString() : null;
