"use client";

import { useEffect, useRef, useState } from "react";
import {
  automaticHeld,
  type Improvement,
  type Readiness,
} from "../../lib/improvement";
import { ImprovementView } from "./ImprovementView";
import { Offer } from "./Offer";
import { StopImprovement } from "./StopImprovement";

/** The improvement at the top of the page, with what the owner can do: stop it while it runs, or
 * decide on its text. */
export function MainImprovement({
  one,
  newest,
  readiness,
}: {
  one: Improvement;
  newest: Improvement;
  readiness: Readiness;
}) {
  const title = useRef<HTMLHeadingElement>(null);
  /** Why a decision was refused. It is here because the offer can be gone after it. */
  const [error, setError] = useState("");
  const waits = one.id === readiness.offer;
  const running = one.state === "running";
  const gone = error !== "" && !waits;
  // biome-ignore lint/correctness/useExhaustiveDependencies: only when the pressed button left the page
  useEffect(() => {
    if (error) title.current?.focus();
  }, [one.id, waits]);
  return (
    <>
      <h2 ref={title} tabIndex={-1}>
        {waits ? "New text" : "Newest improvement"}{" "}
        <span className={`tag ${waits ? "you" : running ? "work" : "none"}`}>
          {waits ? "waits for you" : running ? "evolving" : one.state}
        </span>
      </h2>
      {gone && <p role="alert">{error}</p>}
      {!waits && automaticHeld(readiness, newest) && (
        <p>
          The next improvement does not start by itself after one that failed or
          was stopped. Press “Evolve” when you want it.
        </p>
      )}
      <ImprovementView one={one}>
        {running && (
          <StopImprovement
            key={one.id}
            id={one.id}
            onStopped={() => title.current?.focus()}
          />
        )}
        {waits && (
          <Offer
            key={one.id}
            id={one.id}
            error={error}
            onError={setError}
            onDecided={() => title.current?.focus()}
          />
        )}
      </ImprovementView>
    </>
  );
}
