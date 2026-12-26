"use client";

import { useEffect, useRef, useState } from "react";
import {
  type Improvement,
  type PromptVersion,
  type Readiness,
  versionSource,
  versionsHeld,
} from "../../lib/improvement";
import { chooseVersion } from "../../lib/promptsApi";
import { Ask } from "../systems/Ask";
import { improvementChanged } from "../useWatched";

/** Each version of the prompt, the highest number first. The owner can go back to any one that
 * still fits the files of Meridian. */
export function Versions({
  versions,
  improvements,
  readiness,
}: {
  versions: PromptVersion[];
  improvements: Improvement[];
  readiness: Readiness;
}) {
  const [asked, setAsked] = useState<PromptVersion | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const held = versionsHeld(readiness);
  const canUse = (one: PromptVersion) => one.usable && !one.in_use;

  useEffect(() => {
    if (!held) setError(""); // what stopped the last press is gone
  }, [held]);

  async function use({ improvement_id }: PromptVersion) {
    setBusy(true);
    const refused = await chooseVersion(improvement_id);
    setBusy(false);
    setError(refused);
    setAsked(null);
    title.current?.focus(); // the pressed button leaves
    improvementChanged(); // also after a refusal: another tab was first
  }

  return (
    <>
      <h2 ref={title} tabIndex={-1}>
        Versions
      </h2>
      {error && <p role="alert">{error}</p>}
      {held && versions.some(canUse) && <p className="lead">{held}</p>}
      <table className="queue-waves versions">
        <caption className="sr-only">The versions of the review prompt</caption>
        <thead>
          <tr>
            <th scope="col">Version</th>
            <th scope="col">Text</th>
            <th scope="col">
              <span className="sr-only">Use it</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {versions.map((one) => (
            // not the number: after an update of Meridian two can have the same
            <tr key={one.improvement_id ?? "file"}>
              <th scope="row">
                {one.version}
                {one.in_use && (
                  <>
                    {" "}
                    <span className="tag none">in use</span>
                  </>
                )}
              </th>
              <td>{versionSource(one, improvements)}</td>
              <td className="moves">
                {!one.usable && (
                  <span className="sys-meta">
                    Meridian’s file has changed since
                  </span>
                )}
                {canUse(one) && !held && (
                  <button
                    type="button"
                    onClick={(e) => {
                      opener.current = e.currentTarget;
                      setError("");
                      setAsked(one);
                    }}
                  >
                    Use this version
                    <span className="sr-only">
                      : {one.version}, {versionSource(one, improvements)}
                    </span>
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {asked && (
        <Ask
          key={asked.improvement_id}
          title={`Use version ${asked.version}, ${versionSource(asked, improvements)}?`}
          act="Use this version"
          busy={busy}
          holdsFocus
          error=""
          onAct={() => use(asked)}
          onCancel={() => {
            setAsked(null);
            opener.current?.focus();
          }}
        >
          <p>The next review uses this text.</p>
        </Ask>
      )}
    </>
  );
}
