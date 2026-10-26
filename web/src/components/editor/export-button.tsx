"use client";

import { DownloadIcon, LoaderIcon } from "lucide-react";
import { useState } from "react";
import { useFormContext } from "react-hook-form";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import type { ResumeForm } from "@/lib/resume-form";

import { PLACEHOLDER_RE } from "./bullets-field";

import { describeCompileError } from "@/components/preview/use-compile";

/**
 * Downloads `Name_Role_Resume.pdf` (F5, HLD §6.2). Saves pending edits first, so the file
 * matches what is on screen, and fetches instead of navigating, so a failed compile shows
 * a message instead of a page of JSON.
 */
export function ExportButton({
  resumeId,
  beforeExport,
}: {
  resumeId: string;
  /** Flush autosave; resolves to false when the latest edits could not be saved. */
  beforeExport: () => Promise<boolean>;
}) {
  const [busy, setBusy] = useState(false);
  const { getValues } = useFormContext<ResumeForm>();

  async function exportPdf() {
    setBusy(true);
    try {
      const unfilled = countPlaceholders(getValues());
      if (unfilled > 0) {
        toast.warning(
          `${unfilled} bullet${unfilled === 1 ? " still has" : "s still have"} [X%] placeholders`,
          { description: "Replace them with your real numbers before you send this PDF." },
        );
      }
      const allSaved = await beforeExport();
      if (!allSaved) {
        toast.warning("Some edits are not saved, so the PDF uses your last saved version.");
      }
      // Plain fetch: the body is binary and the filename lives in a header.
      const res = await fetch(`/api/v1/resumes/${resumeId}/export`);
      if (!res.ok) {
        const body = await res.json().catch(() => undefined);
        const failure = describeCompileError(new ApiError(res.status, body));
        toast.error(failure.title, { description: failure.detail });
        return;
      }
      const filename = filenameFrom(res.headers.get("content-disposition")) ?? "Resume.pdf";
      downloadBlob(await res.blob(), filename);
    } catch {
      toast.error("Export failed", { description: "Cannot reach the server." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Button size="sm" onClick={() => void exportPdf()} disabled={busy}>
      {busy ? (
        <LoaderIcon data-icon="inline-start" className="animate-spin" />
      ) : (
        <DownloadIcon data-icon="inline-start" />
      )}
      Export PDF
    </Button>
  );
}

/** Visible bullets that still contain an AI placeholder such as `[X%]`. */
export function countPlaceholders(form: ResumeForm): number {
  const sections = [...form.internships, ...form.projects, ...form.positions];
  return sections
    .flatMap((item) => item.bullets)
    .filter((b) => !b.hidden && PLACEHOLDER_RE.test(b.text)).length;
}

/** RFC 6266: prefer `filename*=UTF-8''…` (keeps Devanagari names), else `filename="…"`. */
export function filenameFrom(header: string | null): string | null {
  if (!header) return null;
  const extended = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (extended) {
    try {
      return decodeURIComponent(extended[1].trim());
    } catch {
      // fall through to the ASCII fallback
    }
  }
  const plain = /filename\s*=\s*"([^"]+)"/i.exec(header) ?? /filename\s*=\s*([^;]+)/i.exec(header);
  return plain ? plain[1].trim() : null;
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  // Give the browser a moment to start the download before freeing the bytes.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
