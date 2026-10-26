import { Suspense } from "react";

import { Editor, EditorSkeleton } from "./editor";

export default function ResumeEditorPage({ params }: PageProps<"/resumes/[id]">) {
  // With Cache Components, params are request-time data: read them inside Suspense so the
  // static shell (the skeleton) can still be prerendered.
  return (
    <Suspense fallback={<EditorSkeleton />}>
      {params.then(({ id }) => (
        <Editor id={id} />
      ))}
    </Suspense>
  );
}
