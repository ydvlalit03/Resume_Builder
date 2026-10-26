import { ResumeList } from "./resume-list";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-4 py-10">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Your resumes</h1>
        <p className="text-sm text-muted-foreground">
          One version per role. Fill your data once, then tailor each copy.
        </p>
      </header>
      <ResumeList />
    </main>
  );
}
