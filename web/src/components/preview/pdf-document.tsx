"use client";

// Browser-only: pdf.js needs a worker and canvas. Load this module with next/dynamic
// and `ssr: false` (see pdf-preview.tsx).
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

// Must be set in the same module that renders <Document> (react-pdf README).
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

export default function PdfDocument({
  pdfId,
  pageCount,
  width,
}: {
  pdfId: string;
  pageCount: number;
  width: number;
}) {
  return (
    // PDFs are content-addressed and served with immutable caching, so revisiting an
    // earlier state of the resume costs no download.
    <Document file={`/api/v1/pdfs/${pdfId}`} className="flex flex-col items-center gap-4">
      {Array.from({ length: pageCount }, (_, i) => (
        <Page
          key={i}
          pageNumber={i + 1}
          width={width}
          className="shadow-md ring-1 ring-foreground/10"
        />
      ))}
    </Document>
  );
}
