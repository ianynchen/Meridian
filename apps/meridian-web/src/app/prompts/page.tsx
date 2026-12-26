"use client";

import Link from "next/link";
import { useRef } from "react";
import type { Prompt } from "@/lib/improvement";
import { readPrompt } from "@/lib/promptsApi";
import { useWatched } from "../useWatched";
import { EarlierImprovement } from "./EarlierImprovement";
import { ImprovementView } from "./ImprovementView";
import { StopImprovement } from "./StopImprovement";

const runs = (p: Prompt) => p.readiness.running !== null;

/** The review prompt: its new reviews, and what each improvement of it did. */
export default function PromptsPage() {
  const { data, error } = useWatched(readPrompt, runs);
  return (
    <main className="prompts-page">
      <div className="head">
        <h1>Prompts</h1>
      </div>
      <p className="lead">
        Meridian writes new texts for its own review prompt and compares them
        with the current text. A better text cannot be used yet.
      </p>
      {error && <p role="alert">{error}</p>}
      {data ? (
        <>
          <Facts prompt={data} />
          <Improvements all={data.improvements} />
        </>
      ) : (
        !error && <p className="lead">Reading the improvements…</p>
      )}
    </main>
  );
}

function Facts({ prompt: { version, readiness: r } }: { prompt: Prompt }) {
  return (
    <dl className="wo-facts">
      <div>
        <dt>Review prompt</dt>
        <dd>version {version}</dd>
      </div>
      <div>
        <dt>New reviews</dt>
        <dd>
          {r.reviews} (a start needs {r.needed})
        </dd>
      </div>
      <div>
        <dt>Bad results</dt>
        <dd>{r.bad}</dd>
      </div>
      <div>
        <dt>Rounds</dt>
        <dd>{r.rounds}</dd>
      </div>
      <div>
        <dd>
          <Link href="/settings#improvement">Change settings</Link>
        </dd>
      </div>
    </dl>
  );
}

function Improvements({
  all: [newest, ...earlier],
}: {
  all: Prompt["improvements"];
}) {
  const title = useRef<HTMLHeadingElement>(null);
  if (!newest)
    return (
      <p className="lead">
        No improvement yet. When enough reviews are judged and one or more has a
        bad result, you can press “Evolve” at the top of each page.
      </p>
    );
  const running = newest.state === "running";
  return (
    <>
      <h2 ref={title} tabIndex={-1}>
        Newest improvement{" "}
        <span className={`tag ${running ? "work" : "none"}`}>
          {running ? "evolving" : newest.state}
        </span>
      </h2>
      <ImprovementView one={newest}>
        {running && (
          <StopImprovement
            key={newest.id}
            id={newest.id}
            onStopped={() => title.current?.focus()}
          />
        )}
      </ImprovementView>
      {earlier.length > 0 && (
        <>
          <h2>Earlier improvements</h2>
          {earlier.map((one) => (
            <EarlierImprovement key={one.id} one={one} />
          ))}
        </>
      )}
    </>
  );
}
