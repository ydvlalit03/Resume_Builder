import { ArrowLeftIcon } from "lucide-react";
import Link from "next/link";

import { ApplicationBoard } from "@/components/tracker/application-board";
import { buttonVariants } from "@/components/ui/button";

export default function ApplicationsPage() {
  return (
    <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-4 px-4 py-8">
      <header className="flex items-center gap-3">
        <Link
          href="/"
          aria-label="All resumes"
          className={buttonVariants({ variant: "ghost", size: "icon-sm" })}
        >
          <ArrowLeftIcon />
        </Link>
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Applications</h1>
          <p className="text-sm text-muted-foreground">
            Every job you apply to, from saved to offer. Drag cards between columns.
          </p>
        </div>
      </header>
      <ApplicationBoard />
    </main>
  );
}
