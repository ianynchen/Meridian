"use client";

import { useRef } from "react";
import { changesByItself, type Prompt } from "@/lib/improvement";
import { readPrompt } from "@/lib/promptsApi";
import { useWatched } from "../useWatched";
import { PromptView } from "./PromptView";

const changes = (p: Prompt) => changesByItself(p.readiness);

/** The review prompt: the new text that waits, its versions, and what each improvement of it did. */
export default function PromptsPage() {
  const { data, error } = useWatched(readPrompt, changes);
  const title = useRef<HTMLHeadingElement>(null);
  return (
    <main className="prompts-page">
      <div className="head">
        <h1 ref={title} tabIndex={-1}>
          Prompts
        </h1>
      </div>
      <p className="lead">
        Meridian writes new texts for its own review prompt and compares them
        with the current text. A review uses a new text only after you approve
        it.
      </p>
      {error && <p role="alert">{error}</p>}
      {data ? (
        <PromptView prompt={data} onKept={() => title.current?.focus()} />
      ) : (
        !error && <p className="lead">Reading the improvements…</p>
      )}
    </main>
  );
}
