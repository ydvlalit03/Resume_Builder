"use client";

/**
 * Autosave for the resume editor (F1, HLD §6 "optimistic locking for autosave", §9).
 *
 * - Saves 1 s after the last change, sending the `version` it last saw.
 * - One PUT in flight at a time. A save due meanwhile waits for it, so a slow save can
 *   never be overtaken by an older one. `flush()` resolves once the save lands.
 * - 409: someone else (another tab) saved first. Autosave stops; the user reloads.
 * - 422: the backend's field errors are put on the form fields; the next change retries.
 * - Leaving the page (or the route going hidden) flushes a pending save.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import type { UseFormReturn } from "react-hook-form";

import { ApiError, errorMessage, type Schemas } from "@/lib/api/client";
import { getResume, queryKeys, saveResumeData } from "@/lib/api/queries";
import {
  fieldForErrorLoc,
  labelForLoc,
  toApi,
  toForm,
  type FieldIssue,
  type ResumeForm,
} from "@/lib/resume-form";

export const SAVE_DEBOUNCE_MS = 1000;

export type SaveStatus = "saved" | "pending" | "saving" | "invalid" | "conflict" | "error";

type ResumeResponse = Schemas["ResumeResponse"];

export function useAutosave({
  resume,
  form,
  onSaved,
}: {
  resume: ResumeResponse;
  form: UseFormReturn<ResumeForm>;
  onSaved?: (saved: ResumeResponse) => void;
}) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [issues, setIssues] = useState<FieldIssue[]>([]);
  const [errorText, setErrorText] = useState<string | null>(null);

  const versionRef = useRef(resume.version);
  // What the server holds, as we would send it. Equal payloads are never re-sent.
  const savedJsonRef = useRef(JSON.stringify(toApi(toForm(resume.data))));
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // The PUT in flight, if any. Resolves to whether it saved.
  const inFlightRef = useRef<Promise<boolean> | null>(null);
  const conflictRef = useRef(false);
  const onSavedRef = useRef(onSaved);
  useEffect(() => {
    onSavedRef.current = onSaved;
  });

  /** Save the current form now. Resolves to true once the server holds exactly it. */
  const flush = useCallback(async (): Promise<boolean> => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
    // Wait out a save in flight, then compare against what it stored.
    while (inFlightRef.current) await inFlightRef.current;
    if (conflictRef.current) return false;

    const data = toApi(form.getValues());
    const json = JSON.stringify(data);
    if (json === savedJsonRef.current) {
      // Back to what the server has (e.g. an edit was undone): nothing to save or fix.
      form.clearErrors();
      setIssues([]);
      setStatus("saved");
      return true;
    }

    setStatus("saving");
    const request = (async () => {
      try {
        const saved = await saveResumeData(resume.id, { version: versionRef.current, data });
        versionRef.current = saved.version;
        savedJsonRef.current = json;
        form.clearErrors();
        setIssues([]);
        setErrorText(null);
        queryClient.setQueryData(queryKeys.resume(resume.id), saved);
        setStatus("saved");
        onSavedRef.current?.(saved);
        return true;
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          conflictRef.current = true;
          setStatus("conflict");
        } else if (error instanceof ApiError && error.status === 422) {
          const found = issuesFrom(error);
          form.clearErrors();
          for (const issue of found) {
            form.setError(issue.field as never, { type: "server", message: issue.message });
          }
          setIssues(found);
          setStatus("invalid");
        } else {
          setErrorText(errorMessage(error));
          setStatus("error");
        }
        return false;
      } finally {
        inFlightRef.current = null;
      }
    })();
    inFlightRef.current = request;
    // Edits typed meanwhile restarted the debounce timer, which saves them next.
    return request;
  }, [form, queryClient, resume.id]);

  // Every change (re)starts the debounce timer.
  useEffect(() => {
    const subscription = form.watch(() => {
      if (conflictRef.current) return;
      setStatus((s) => (s === "saving" ? s : "pending"));
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = setTimeout(() => void flush(), SAVE_DEBOUNCE_MS);
    });
    return () => {
      subscription.unsubscribe();
      // Unmounting or hidden by navigation: don't drop the last keystrokes.
      if (timerRef.current) void flush();
    };
  }, [form, flush]);

  // Closing the tab with unsaved changes: let the browser ask first.
  useEffect(() => {
    if (status !== "pending" && status !== "saving") return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [status]);

  /** After a 409: take the server's latest version, dropping local unsaved edits. */
  const reload = useCallback(async () => {
    const latest = await queryClient.fetchQuery({
      queryKey: queryKeys.resume(resume.id),
      queryFn: () => getResume(resume.id),
      staleTime: 0,
    });
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
    versionRef.current = latest.version;
    const next = toForm(latest.data);
    savedJsonRef.current = JSON.stringify(toApi(next));
    conflictRef.current = false;
    form.reset(next);
    setIssues([]);
    setStatus("saved");
    onSavedRef.current?.(latest);
  }, [form, queryClient, resume.id]);

  return { status, issues, errorText, flush, reload };
}

function issuesFrom(error: ApiError): FieldIssue[] {
  const errors = error.body?.errors ?? [];
  return errors.map((e) => {
    // ["body", "data", ...path]; anything else (e.g. "version") has no field.
    const path = e.loc[0] === "body" && e.loc[1] === "data" ? e.loc.slice(2) : e.loc;
    return { field: fieldForErrorLoc(path), label: labelForLoc(path), message: e.msg };
  });
}
