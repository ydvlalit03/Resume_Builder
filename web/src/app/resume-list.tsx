"use client";

import { useQuery } from "@tanstack/react-query";

import { errorMessage } from "@/lib/api/client";
import { listResumes, queryKeys } from "@/lib/api/queries";

export function ResumeList() {
  const { data, error, isPending, isError } = useQuery({
    queryKey: queryKeys.resumes,
    queryFn: listResumes,
  });

  if (isPending) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (isError) return <p className="text-sm text-destructive">{errorMessage(error)}</p>;
  if (data.length === 0) return <p className="text-sm text-muted-foreground">No resumes yet.</p>;

  return (
    <ul className="divide-y rounded-lg border">
      {data.map((resume) => (
        <li key={resume.id} className="flex items-center justify-between px-4 py-3">
          <span className="font-medium">{resume.title}</span>
          <span className="text-sm text-muted-foreground">{resume.role_label}</span>
        </li>
      ))}
    </ul>
  );
}
