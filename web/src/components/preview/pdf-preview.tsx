"use client";

import { AlertTriangleIcon, LoaderIcon, RefreshCwIcon } from "lucide-react";
import dynamic from "next/dynamic";
import { Component, startTransition, Suspense, useEffect, useState, type ReactNode } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { describeCompileError, type CompileResult } from "./use-compile";

const PdfDocument = dynamic(() => import("./pdf-document"), { ssr: false });

type Shown = { pdfId: string; pageCount: number };

export function PdfPreview({
  result,
  error,
  compiling,
  onRefresh,
  overflowAction,
}: {
  result: CompileResult | null;
  error: unknown;
  compiling: boolean;
  onRefresh: () => void;
  /** Extra controls in the overflow banner, e.g. "Shorten with AI" (T4.1). */
  overflowAction?: (
    longest: NonNullable<CompileResult["overflow"]>["longest_bullets"],
  ) => ReactNode;
}) {
  const [shown, setShown] = useState<Shown | null>(null);
  const [setPane, paneWidth] = useElementWidth();

  // Swap PDFs in a transition: the current PDF stays on screen until the new one is ready,
  // so the preview never flashes empty while typing.
  useEffect(() => {
    if (!result) return;
    startTransition(() => setShown({ pdfId: result.pdf_id, pageCount: result.page_count }));
  }, [result]);

  const failure = error ? describeCompileError(error) : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b bg-background px-4 py-2 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">Preview</span>
        {result && (
          <Badge variant={result.page_count > 1 ? "destructive" : "secondary"}>
            {result.page_count} page{result.page_count === 1 ? "" : "s"}
          </Badge>
        )}
        {compiling ? (
          <span className="inline-flex items-center gap-1">
            <LoaderIcon className="size-3.5 animate-spin" /> Compiling…
          </span>
        ) : result ? (
          <span>{result.cached ? "cached" : `compiled in ${formatMs(result.compile_ms)}`}</span>
        ) : null}
        <Button
          variant="outline"
          size="sm"
          className="ml-auto"
          onClick={onRefresh}
          disabled={compiling}
        >
          <RefreshCwIcon data-icon="inline-start" />
          Refresh
        </Button>
      </div>

      <div ref={setPane} className="min-h-0 flex-1 overflow-y-auto p-4">
        {failure && (
          <Alert variant="destructive" className="mb-4">
            <AlertTriangleIcon />
            <AlertTitle>{failure.title}</AlertTitle>
            <AlertDescription>
              <p>{failure.detail}</p>
              {failure.log && (
                <details className="mt-2 w-full">
                  <summary className="cursor-pointer">TeX log</summary>
                  <pre className="mt-2 max-h-64 overflow-auto rounded bg-muted p-2 text-[11px] whitespace-pre-wrap text-foreground">
                    {failure.log}
                  </pre>
                </details>
              )}
            </AlertDescription>
          </Alert>
        )}

        {result?.overflow && (
          <Alert className="mb-4 border-amber-500/50">
            <AlertTriangleIcon className="text-amber-600" />
            <AlertTitle>Over one page</AlertTitle>
            <AlertDescription>
              <p>Recruiters expect one page from a fresher. The longest bullets are:</p>
              <ul className="mt-1 list-disc pl-4">
                {result.overflow.longest_bullets.map((b) => (
                  <li key={b.id}>
                    {b.text} <span className="text-muted-foreground">({b.length} chars)</span>
                  </li>
                ))}
              </ul>
              {overflowAction?.(result.overflow.longest_bullets)}
            </AlertDescription>
          </Alert>
        )}

        {shown && paneWidth > 0 ? (
          <div data-pdf-id={shown.pdfId} data-testid="pdf-preview">
            <PdfErrorBoundary resetKey={shown.pdfId}>
              <Suspense fallback={<PreviewPlaceholder>Loading PDF…</PreviewPlaceholder>}>
                <PdfDocument
                  pdfId={shown.pdfId}
                  pageCount={shown.pageCount}
                  // Fit the pane, but never wider than an A4 page at ~100% zoom.
                  width={Math.min(paneWidth - 32, 800)}
                />
              </Suspense>
            </PdfErrorBoundary>
          </div>
        ) : (
          !failure && <PreviewPlaceholder>Compiling your first preview…</PreviewPlaceholder>
        )}
      </div>
    </div>
  );
}

function PreviewPlaceholder({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-full min-h-64 items-center justify-center text-sm text-muted-foreground">
      {children}
    </div>
  );
}

function formatMs(ms: number) {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** A callback ref and the element's current content width. */
function useElementWidth() {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);
  return [setElement, width] as const;
}

class PdfErrorBoundary extends Component<
  { resetKey: string; children: ReactNode },
  { hasError: boolean }
> {
  state = { hasError: false };

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidUpdate(prev: { resetKey: string }) {
    // A new PDF clears the error, so one bad download doesn't break later previews.
    if (this.state.hasError && prev.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false });
    }
  }

  render() {
    if (this.state.hasError) {
      return <PreviewPlaceholder>Could not display this PDF. Try Refresh.</PreviewPlaceholder>;
    }
    return this.props.children;
  }
}
