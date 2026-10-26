"use client";

/**
 * Compile scheduling for the live preview (F2, HLD §7.1).
 *
 * - `schedule()` compiles 2 s after the last call (the editor calls it after each save).
 * - `compileNow()` compiles at once (mount, Refresh, template switch).
 * - Out-of-order responses are dropped: every request takes a sequence number, and only the
 *   newest one may update state. The previous request is also aborted, which saves the
 *   browser a download but is not relied on: a response can already be in flight.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError, unwrap, type Schemas } from "@/lib/api/client";

export const COMPILE_DEBOUNCE_MS = 2000;

export type CompileResult = Schemas["CompileResponse"];

export function useCompile(resumeId: string) {
  const [result, setResult] = useState<CompileResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [compiling, setCompiling] = useState(false);

  const seqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const compileNow = useCallback(async () => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = null;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const seq = ++seqRef.current;

    setCompiling(true);
    try {
      const compiled = await unwrap(
        api.POST("/api/v1/resumes/{resume_id}/compile", {
          params: { path: { resume_id: resumeId } },
          signal: controller.signal,
        }),
      );
      if (seq !== seqRef.current) return; // a newer compile was started: ignore this one
      setResult(compiled);
      setError(null);
    } catch (e) {
      if (seq !== seqRef.current || controller.signal.aborted) return;
      setError(e);
    } finally {
      if (seq === seqRef.current) setCompiling(false);
    }
  }, [resumeId]);

  const schedule = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => void compileNow(), COMPILE_DEBOUNCE_MS);
  }, [compileNow]);

  // First preview as soon as the editor opens (from a timer, not the effect body itself).
  useEffect(() => {
    timerRef.current = setTimeout(() => void compileNow(), 0);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      abortRef.current?.abort();
    };
  }, [compileNow]);

  return { result, error, compiling, compileNow, schedule };
}

/** What to tell the user about a failed compile (error shapes from HLD §6.2). */
export function describeCompileError(error: unknown): {
  title: string;
  detail: string;
  log?: string;
} {
  if (error instanceof ApiError) {
    const type = error.body?.type;
    if (type === "compile_failed") {
      return {
        title: "The template could not typeset this resume",
        detail: "This is a template bug, not something you typed. The TeX log is below.",
        log: error.body?.log ?? undefined,
      };
    }
    if (type === "compile_timeout") {
      return { title: "Compiling took too long", detail: "It was stopped after 10 s. Try again." };
    }
    if (type === "compiler_unavailable") {
      return { title: "The compiler is busy or down", detail: "Try Refresh in a few seconds." };
    }
    return { title: "Preview failed", detail: error.body?.detail ?? error.message };
  }
  return { title: "Preview failed", detail: "Cannot reach the server. Is the backend running?" };
}
