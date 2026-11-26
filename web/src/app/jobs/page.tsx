import { ArrowLeftIcon, KanbanSquareIcon } from "lucide-react";
import Link from "next/link";

import { JobBoard } from "@/components/jobs/job-board";
import { buttonVariants } from "@/components/ui/button";

export default function JobsPage() {
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-4 px-4 py-8">
      <header className="flex items-center gap-3">
        <Link
          href="/"
          aria-label="All resumes"
          className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
        >
          <ArrowLeftIcon />
        </Link>
        <div className="flex-1">
          <h1 className="text-2xl font-semibold tracking-tight">Jobs</h1>
          <p className="text-sm text-muted-foreground">
            Open roles from the companies you follow, fetched daily. YC companies and roles that say
            intern or entry level come first.
          </p>
        </div>
        <Link href="/applications" className={buttonVariants({ variant: "outline", size: "sm" })}>
          <KanbanSquareIcon data-icon="inline-start" />
          Applications
        </Link>
      </header>
      <JobBoard />
    </main>
  );
}
