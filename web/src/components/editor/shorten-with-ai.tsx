"use client";

import { useMutation } from "@tanstack/react-query";
import { CheckIcon, LoaderIcon, ScissorsIcon, XIcon } from "lucide-react";
import { useContext, useState } from "react";
import { useFormContext, type FieldPath } from "react-hook-form";

import { Button } from "@/components/ui/button";
import { errorMessage, type Schemas } from "@/lib/api/client";
import { sendBulletEvent, shortenBullets } from "@/lib/api/queries";
import type { ResumeForm } from "@/lib/resume-form";

import { AiEditorContext, Highlighted } from "./ai-panel";

type LongBullet = Schemas["LongestBullet"];
type Card = Schemas["ShortenProposal"] & { index: number };

const SECTIONS = ["internships", "projects", "positions"] as const;

/** Where a bullet lives in the form, found by its stable id (HLD §5.1). */
function bulletTextPath(form: ResumeForm, bulletId: string): FieldPath<ResumeForm> | null {
  for (const section of SECTIONS) {
    for (const [i, item] of form[section].entries()) {
      const j = item.bullets.findIndex((b) => b.id === bulletId);
      if (j !== -1) return `${section}.${i}.bullets.${j}.text`;
    }
  }
  return null;
}

/**
 * "Shorten with AI" inside the overflow banner (F6, HLD §7.4). Proposals replace the
 * bullet's text in the form; autosave saves, the preview recompiles, and the banner goes
 * away once the resume fits. If it still overflows, the banner offers the next longest.
 */
export function ShortenWithAi({ bullets }: { bullets: LongBullet[] }) {
  const ai = useContext(AiEditorContext);
  const { getValues, setValue } = useFormContext<ResumeForm>();
  const [generationId, setGenerationId] = useState<string | null>(null);
  const [cards, setCards] = useState<Card[]>([]);
  const [unchanged, setUnchanged] = useState(0);

  const shorten = useMutation({
    mutationFn: async () => {
      if (!(await ai?.flush())) throw new Error("Fix the highlighted fields first, then retry.");
      return shortenBullets({ resume_id: ai!.resumeId, bullet_ids: bullets.map((b) => b.id) });
    },
    onSuccess: (res) => {
      setGenerationId(res.generation_id);
      setCards(res.bullets.map((b, index) => ({ ...b, index })));
      setUnchanged(res.unchanged.length);
    },
  });

  if (!ai) return null;

  function record(card: Card, action: "accepted" | "discarded") {
    if (!generationId) return;
    sendBulletEvent({
      generation_id: generationId,
      bullet_index: card.index,
      action,
      final_text: action === "accepted" ? card.proposal.text : null,
    }).catch(() => undefined);
  }

  function accept(card: Card) {
    const path = bulletTextPath(getValues(), card.bullet_id);
    if (path) setValue(path, card.proposal.text, { shouldDirty: true });
    record(card, "accepted");
    setCards((cs) => cs.filter((c) => c.bullet_id !== card.bullet_id));
  }

  function discard(card: Card) {
    record(card, "discarded");
    setCards((cs) => cs.filter((c) => c.bullet_id !== card.bullet_id));
  }

  if (cards.length === 0) {
    return (
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={shorten.isPending}
          onClick={() => shorten.mutate()}
        >
          {shorten.isPending ? (
            <LoaderIcon data-icon="inline-start" className="animate-spin" />
          ) : (
            <ScissorsIcon data-icon="inline-start" />
          )}
          Shorten with AI
        </Button>
        {shorten.isError && (
          <span role="alert" className="text-xs text-destructive">
            {errorMessage(shorten.error)}
          </span>
        )}
      </div>
    );
  }

  return (
    <div className="mt-2 flex flex-col gap-2" aria-label="Shorter versions">
      {cards.map((card) => (
        <div key={card.bullet_id} className="rounded-md border bg-background p-2" data-shorten>
          <p className="text-xs text-muted-foreground line-through">{card.original}</p>
          <p className="mt-1 text-sm text-foreground">
            <Highlighted text={card.proposal.text} spans={card.proposal.placeholders} />{" "}
            <span className="text-xs text-emerald-700">
              −{card.original.length - card.proposal.text.length} chars
            </span>
          </p>
          <div className="mt-1.5 flex gap-1">
            <Button type="button" size="xs" onClick={() => accept(card)}>
              <CheckIcon data-icon="inline-start" />
              Accept
            </Button>
            <Button type="button" size="xs" variant="ghost" onClick={() => discard(card)}>
              <XIcon data-icon="inline-start" />
              Keep original
            </Button>
          </div>
        </div>
      ))}
      <div className="flex items-center gap-2">
        <Button type="button" size="sm" onClick={() => cards.forEach(accept)}>
          <CheckIcon data-icon="inline-start" />
          Accept all
        </Button>
        {unchanged > 0 && (
          <span className="text-xs text-muted-foreground">
            {unchanged} bullet{unchanged === 1 ? "" : "s"} could not be shortened.
          </span>
        )}
      </div>
    </div>
  );
}
