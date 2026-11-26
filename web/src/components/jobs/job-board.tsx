"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookmarkCheckIcon,
  BookmarkPlusIcon,
  ExternalLinkIcon,
  LoaderIcon,
  RefreshCwIcon,
  TargetIcon,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { daysAgo } from "@/components/tracker/stages";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Schemas } from "@/lib/api/client";
import {
  createApplication,
  getJob,
  listApplications,
  listJobs,
  listResumes,
  queryKeys,
  refreshJobs,
  type JobListParams,
} from "@/lib/api/queries";

type Job = Schemas["JobSummary"];
type Level = Job["level"];

const PAGE = 30;
const LEVELS: { value: Level; label: string }[] = [
  { value: "intern", label: "Intern" },
  { value: "entry", label: "Entry level" },
  { value: "unspecified", label: "Level not stated" },
  { value: "senior", label: "Senior" },
];
const SOURCE_LABEL: Record<string, string> = {
  greenhouse: "Greenhouse",
  lever: "Lever",
  adzuna: "Adzuna",
};
const selectClass =
  "h-8 rounded-lg border border-input bg-transparent px-2 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

/** Session storage keys the Job match tab reads (components/editor/job-match.tsx). */
const matchKeys = (resumeId: string) => [
  `match:jd:${resumeId}`,
  `match:result:${resumeId}`,
  `tailor:proposal:${resumeId}`,
];

/**
 * Jobs from the scheduled fetch (T5.6): YC companies first, then roles that say intern or
 * entry level, then newest. Save one to the tracker, or open it in a resume's Job match.
 */
export function JobBoard() {
  const [levels, setLevels] = useState<Level[]>(["intern", "entry", "unspecified"]);
  const [remote, setRemote] = useState(false);
  const [yc, setYc] = useState(false);
  const [q, setQ] = useState("");
  const [location, setLocation] = useState("");
  const params: JobListParams = {
    level: levels,
    remote,
    yc,
    q: q.trim() || undefined,
    location: location.trim() || undefined,
    limit: PAGE,
  };

  const jobs = useInfiniteQuery({
    queryKey: queryKeys.jobList(params),
    queryFn: ({ pageParam }) => listJobs({ ...params, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, p) => n + p.items.length, 0);
      return loaded < last.total ? loaded : undefined;
    },
    placeholderData: (prev) => prev,
  });
  const items = jobs.data?.pages.flatMap((p) => p.items) ?? [];
  const first = jobs.data?.pages[0];

  const queryClient = useQueryClient();
  const refresh = useMutation({
    mutationFn: refreshJobs,
    onSuccess: (run) => {
      toast.success(
        `Found ${run.found} jobs, ${run.new} new` + (run.closed ? `, ${run.closed} closed` : ""),
      );
      void queryClient.invalidateQueries({ queryKey: queryKeys.jobs });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const toggleLevel = (level: Level, on: boolean) =>
    setLevels((prev) => (on ? [...prev, level] : prev.filter((l) => l !== level)));

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3 rounded-md border bg-muted/40 p-3">
        <div className="flex flex-col gap-1">
          <Label htmlFor="jobs-q">Search</Label>
          <Input
            id="jobs-q"
            className="w-56"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Title or company"
          />
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="jobs-location">Location</Label>
          <Input
            id="jobs-location"
            className="w-44"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            placeholder="e.g. Bengaluru"
          />
        </div>
        <fieldset className="flex flex-wrap items-center gap-3">
          <legend className="sr-only">Level</legend>
          {LEVELS.map((l) => (
            <label key={l.value} className="flex items-center gap-1.5 text-sm">
              <Checkbox
                checked={levels.includes(l.value)}
                onCheckedChange={(on) => toggleLevel(l.value, on)}
              />
              {l.label}
            </label>
          ))}
        </fieldset>
        <label className="flex items-center gap-1.5 text-sm">
          <Checkbox checked={remote} onCheckedChange={setRemote} />
          Remote only
        </label>
        <label className="flex items-center gap-1.5 text-sm">
          <Checkbox checked={yc} onCheckedChange={setYc} />
          YC only
        </label>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="ml-auto"
          disabled={refresh.isPending}
          onClick={() => refresh.mutate()}
        >
          {refresh.isPending ? (
            <LoaderIcon data-icon="inline-start" className="animate-spin" />
          ) : (
            <RefreshCwIcon data-icon="inline-start" />
          )}
          {refresh.isPending ? "Fetching…" : "Refresh now"}
        </Button>
      </div>

      {first && (
        <p className="text-xs text-muted-foreground" data-testid="jobs-status">
          {first.total} jobs
          {first.last_run
            ? ` · last fetched ${daysAgo(first.last_run.started_at)} from ${first.last_run.sources.join(", ")}`
            : " · not fetched yet: press Refresh now"}
          {first.last_run && first.last_run.failures.length > 0 && (
            <span className="text-amber-700">
              {" "}
              · {first.last_run.failures.length} board(s) failed:{" "}
              {first.last_run.failures.join("; ")}
            </span>
          )}
        </p>
      )}

      {jobs.isPending ? (
        <div className="flex flex-col gap-2">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      ) : jobs.isError ? (
        <p role="alert" className="text-sm text-destructive">
          {errorMessage(jobs.error)}
        </p>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No jobs match these filters.</p>
      ) : (
        <ul className="flex flex-col gap-2" aria-label="Jobs">
          {items.map((job) => (
            <JobCard key={job.id} job={job} />
          ))}
        </ul>
      )}

      {jobs.hasNextPage && (
        <Button
          type="button"
          variant="outline"
          className="self-center"
          disabled={jobs.isFetchingNextPage}
          onClick={() => void jobs.fetchNextPage()}
        >
          {jobs.isFetchingNextPage ? "Loading…" : "Show more"}
        </Button>
      )}
    </div>
  );
}

function JobCard({ job }: { job: Job }) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const applications = useQuery({ queryKey: queryKeys.applications, queryFn: listApplications });
  const resumes = useQuery({ queryKey: queryKeys.resumes, queryFn: listResumes });
  const saved = useMemo(
    () => applications.data?.some((a) => a.job_id === job.id) ?? false,
    [applications.data, job.id],
  );
  const [resumeId, setResumeId] = useState("");

  const save = useMutation({
    mutationFn: () =>
      createApplication({
        company: job.company,
        title: job.title,
        url: job.url,
        stage: "saved",
        source: SOURCE_LABEL[job.source] ?? job.source,
        job_id: job.id,
        notes: "",
      }),
    onSuccess: () => {
      toast.success(`Saved ${job.company}: ${job.title} to your tracker`);
      void queryClient.invalidateQueries({ queryKey: queryKeys.applications });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  const openMatch = useMutation({
    mutationFn: () => getJob(job.id),
    onSuccess: (detail) => {
      try {
        const [jdKey, ...stale] = matchKeys(resumeId);
        sessionStorage.setItem(jdKey, JSON.stringify(detail.description));
        for (const key of stale) sessionStorage.removeItem(key);
      } catch {
        // storage blocked: the tab opens empty and the JD can be pasted
      }
      if (detail.description_is_snippet) {
        toast.warning("Only a snippet of this job is available: paste the full description.");
      }
      router.push(`/resumes/${resumeId}?tab=match`);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });

  return (
    <li
      aria-label={`${job.company}: ${job.title}`}
      className="flex flex-col gap-2 rounded-md border bg-background px-3 py-2 sm:flex-row sm:items-center"
    >
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">{job.company}</span>
          {job.yc && (
            <Badge variant="secondary" className="text-orange-700">
              YC
            </Badge>
          )}
          <Badge variant="outline">{LEVELS.find((l) => l.value === job.level)?.label}</Badge>
          {job.work_mode !== "unknown" && (
            <Badge variant="outline" className="capitalize">
              {job.work_mode}
            </Badge>
          )}
        </div>
        <a
          href={job.url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 text-sm underline-offset-2 hover:underline"
        >
          {job.title}
          <ExternalLinkIcon className="size-3" />
        </a>
        <p className="text-xs text-muted-foreground">
          {[
            job.location,
            job.team,
            job.posted_at ? `posted ${daysAgo(job.posted_at)}` : null,
            SOURCE_LABEL[job.source] ?? job.source,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label={`Resume to match with ${job.company}: ${job.title}`}
          className={selectClass}
          value={resumeId}
          onChange={(e) => setResumeId(e.target.value)}
        >
          <option value="">Match with…</option>
          {resumes.data?.map((r) => (
            <option key={r.id} value={r.id}>
              {r.title}
            </option>
          ))}
        </select>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!resumeId || openMatch.isPending}
          onClick={() => openMatch.mutate()}
        >
          <TargetIcon data-icon="inline-start" />
          Match
        </Button>
        <Button
          type="button"
          size="sm"
          variant={saved ? "ghost" : "outline"}
          disabled={saved || save.isPending}
          onClick={() => save.mutate()}
        >
          {saved ? (
            <BookmarkCheckIcon data-icon="inline-start" />
          ) : (
            <BookmarkPlusIcon data-icon="inline-start" />
          )}
          {saved ? "Saved" : "Save"}
        </Button>
      </div>
    </li>
  );
}
