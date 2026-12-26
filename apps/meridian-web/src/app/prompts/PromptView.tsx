import Link from "next/link";
import { madeBy, type Prompt } from "../../lib/improvement";
import { EarlierImprovement } from "./EarlierImprovement";
import { LeftNotice } from "./LeftNotice";
import { MainImprovement } from "./MainImprovement";
import { Versions } from "./Versions";

/** All of the page "Prompts" under its lead. The text that waits for the owner is first; without
 * one, the newest improvement. */
export function PromptView({
  prompt,
  onKept,
}: {
  prompt: Prompt;
  /** The notice of an update left the page, and with it the pressed button. */
  onKept: () => void;
}) {
  const { improvements: all, readiness, versions, left } = prompt;
  const main = all.find((one) => one.id === readiness.offer) ?? all[0];
  const others = all.filter((one) => one !== main);
  return (
    <>
      <Facts prompt={prompt} />
      {left && (
        <LeftNotice running={readiness.running !== null} onKept={onKept} />
      )}
      {main ? (
        <MainImprovement
          key={all[0].id} // a new improvement ends the message of the last press
          one={main}
          newest={all[0]}
          readiness={readiness}
        />
      ) : (
        <NoneYet automatic={readiness.automatic} />
      )}
      <Versions versions={versions} improvements={all} readiness={readiness} />
      {others.length > 0 && (
        <>
          <h2>{main === all[0] ? "Earlier" : "Other"} improvements</h2>
          {others.map((one) => (
            <EarlierImprovement key={one.id} one={one} />
          ))}
        </>
      )}
    </>
  );
}

function Facts({ prompt }: { prompt: Prompt }) {
  const { version, versions, improvements, readiness: r } = prompt;
  const used = versions.find((one) => one.in_use);
  const made = used && madeBy(used, improvements);
  return (
    <dl className="wo-facts">
      <div>
        <dt>Review prompt</dt>
        <dd>
          version {version},{" "}
          {made ? `from the ${made}` : "the file of Meridian"}
        </dd>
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
        <dt>Start</dt>
        <dd>{r.automatic ? "automatic" : "manual"}</dd>
      </div>
      <div>
        <dd>
          <Link href="/settings#improvement">Change settings</Link>
        </dd>
      </div>
    </dl>
  );
}

const NoneYet = ({ automatic }: { automatic: boolean }) => (
  <p className="lead">
    No improvement yet. When enough reviews are judged and one or more has a bad
    result,{" "}
    {automatic
      ? "one starts by itself. You can also press “Evolve” at the top of each page."
      : "you can press “Evolve” at the top of each page."}
  </p>
);
