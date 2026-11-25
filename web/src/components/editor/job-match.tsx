"use client";

import { useMutation } from "@tanstack/react-query";
import { LoaderIcon, TargetIcon } from "lucide-react";
import { useContext, useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { matchResume } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

import { AiEditorContext } from "./ai-panel";
import { SectionHeader } from "./fields";
import { TailorPanel } from "./tailor-review";

type Match = Schemas["MatchResponse"];
type Skill = Match["skills"][number];

const GROUPS: { status: Skill["status"]; title: string; hint: string; tone: string }[] = [
  {
    status: "missing",
    title: "Missing",
    hint: "The job asks for these and your resume never shows them.",
    tone: "text-destructive",
  },
  {
    status: "listed",
    title: "Listed only",
    hint: "Only in your skills section. Show them in a bullet or project to get full points.",
    tone: "text-amber-700",
  },
  {
    status: "demonstrated",
    title: "Demonstrated",
    hint: "A bullet, project or role shows these.",
    tone: "text-emerald-700",
  },
];

/** Session storage, so the JD and result survive tab switches (panels unmount). */
function useSessionState<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = sessionStorage.getItem(key);
      return raw ? (JSON.parse(raw) as T) : initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
      // storage full or blocked: the state still works for this view
    }
  }, [key, value]);
  return [value, setValue] as const;
}

/**
 * How well this version fits a job (T5.1). Explainable on purpose: every skill shows the
 * JD line that asks for it and where the resume shows it, and the score is their sum.
 */
export function JobMatchSection() {
  const ai = useContext(AiEditorContext);
  const resumeId = ai?.resumeId ?? "none";
  const [jd, setJd] = useSessionState(`match:jd:${resumeId}`, "");
  const [result, setResult] = useSessionState<Match | null>(`match:result:${resumeId}`, null);
  const [proposal, setProposal] = useSessionState<Schemas["TailorProposalResponse"] | null>(
    `tailor:proposal:${resumeId}`,
    null,
  );

  const run = useMutation({
    mutationFn: async () => {
      // Match what is saved: flush pending edits first.
      if (ai && !(await ai.flush())) throw new Error("Fix the highlighted fields first.");
      return matchResume({ resume_id: resumeId, jd_text: jd, use_llm: true });
    },
    onSuccess: setResult,
  });

  return (
    <div className="flex flex-col gap-4">
      <SectionHeader
        title="Job match"
        description="Paste a job description to see which of its skills this version shows, then get suggested edits for it."
      />
      <Textarea
        aria-label="Job description"
        rows={8}
        value={jd}
        onChange={(e) => setJd(e.target.value)}
        placeholder="Paste the full job description here…"
      />
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          disabled={jd.trim().length < 50 || run.isPending}
          onClick={() => run.mutate()}
        >
          {run.isPending ? (
            <LoaderIcon data-icon="inline-start" className="animate-spin" />
          ) : (
            <TargetIcon data-icon="inline-start" />
          )}
          {result ? "Check again" : "Check match"}
        </Button>
        {jd.trim().length > 0 && jd.trim().length < 50 && (
          <span className="text-xs text-muted-foreground">Paste the whole description.</span>
        )}
        {run.isError && (
          <span role="alert" className="text-xs text-destructive">
            {errorMessage(run.error)}
          </span>
        )}
      </div>

      {result && <MatchResult result={result} />}
      <TailorPanel jd={jd} proposal={proposal} onProposal={setProposal} />
    </div>
  );
}

function MatchResult({ result }: { result: Match }) {
  const tone =
    result.score >= 75
      ? "text-emerald-700"
      : result.score >= 50
        ? "text-amber-700"
        : "text-destructive";
  return (
    <section aria-label="Match result" className="flex flex-col gap-4" data-testid="match-result">
      <div className="flex items-end gap-4">
        <p className={cn("text-4xl font-semibold tabular-nums", tone)} data-testid="match-score">
          {result.score}
          <span className="text-base text-muted-foreground">/100</span>
        </p>
        <p className="pb-1 text-xs text-muted-foreground">
          {result.points} of {result.possible} points · required skills count double, skills that
          are only listed count 75%
        </p>
      </div>
      {result.note && <p className="text-xs text-muted-foreground">{result.note}</p>}

      {GROUPS.map((group) => {
        const skills = result.skills.filter((s) => s.status === group.status);
        if (skills.length === 0) return null;
        return (
          <div key={group.status} className="flex flex-col gap-1.5">
            <h3 className={cn("text-sm font-medium", group.tone)}>
              {group.title} ({skills.length})
            </h3>
            <p className="text-xs text-muted-foreground">{group.hint}</p>
            <ul className="flex flex-col gap-1.5" aria-label={group.title}>
              {skills.map((s) => (
                <li key={s.name} className="rounded-md border bg-background px-3 py-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{s.name}</span>
                    <Badge variant={s.importance === "required" ? "secondary" : "outline"}>
                      {s.importance}
                    </Badge>
                    <span className="ml-auto text-xs text-muted-foreground tabular-nums">
                      {s.points}/{s.weight} pts
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs text-muted-foreground">JD: “{s.jd_evidence}”</p>
                  {s.evidence.map((e) => (
                    <p key={e.where + e.text} className="text-xs text-muted-foreground">
                      {e.where}: {e.text}
                    </p>
                  ))}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
