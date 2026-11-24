"use client";

import { useQuery } from "@tanstack/react-query";

import { getResponseRates, queryKeys } from "@/lib/api/queries";

const pct = (rate: number | null | undefined) =>
  rate == null ? "–" : `${Math.round(rate * 100)}%`;
const weekLabel = (iso: string) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

/** Gate M5 at a glance: latest week's response rate against the week-1 baseline (T5.8). */
export function ResponseRate() {
  const { data } = useQuery({ queryKey: queryKeys.responseRates, queryFn: getResponseRates });
  if (!data?.baseline) {
    return (
      <p className="text-sm text-muted-foreground">
        Log the applications you send this week: they become your baseline response rate.
      </p>
    );
  }
  const { baseline, latest } = data;
  const comparing = latest && latest.week_start !== baseline.week_start;
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm" data-testid="response-rate">
      <div>
        <dt className="inline text-muted-foreground">Overall response rate </dt>
        <dd className="inline font-medium">{pct(data.overall_response_rate)}</dd>
      </div>
      <div>
        <dt className="inline text-muted-foreground">
          Baseline (week of {weekLabel(baseline.week_start)}){" "}
        </dt>
        <dd className="inline font-medium">
          {pct(baseline.response_rate)} of {baseline.applied}
        </dd>
      </div>
      {comparing && (
        <div>
          <dt className="inline text-muted-foreground">
            Latest (week of {weekLabel(latest.week_start)}){" "}
          </dt>
          <dd
            className={
              data.beats_baseline ? "inline font-medium text-emerald-700" : "inline font-medium"
            }
          >
            {pct(latest.response_rate)} of {latest.applied}
            {latest.too_recent > 0 && (
              <span className="font-normal text-muted-foreground">
                {" "}
                ({latest.too_recent} still waiting)
              </span>
            )}
          </dd>
        </div>
      )}
    </dl>
  );
}
