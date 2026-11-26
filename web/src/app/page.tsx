import { BriefcaseIcon, KanbanSquareIcon } from "lucide-react";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";

import { ResumeList } from "./resume-list";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 py-10">
      <header className="flex items-start gap-2">
        <div className="flex-1">
          <h1 className="text-2xl font-semibold tracking-tight">Your resumes</h1>
          <p className="text-sm text-muted-foreground">
            One version per role. Fill your data once, then tailor each copy.
          </p>
        </div>
        <Link href="/jobs" className={buttonVariants({ variant: "outline", size: "sm" })}>
          <BriefcaseIcon data-icon="inline-start" />
          Jobs
        </Link>
        <Link href="/applications" className={buttonVariants({ variant: "outline", size: "sm" })}>
          <KanbanSquareIcon data-icon="inline-start" />
          Applications
        </Link>
      </header>
      <ResumeList />
    </main>
  );
}
