import { closedText, type ProjectProgress, STATE } from "@/lib/progress";
import type { Mark } from "@/lib/projectsApi";
import { Ask } from "../../systems/Ask";
import { Where } from "../ProjectRow";
import { Tag } from "../parts";

/** The state of the project, and what a person can do about it: mark it, or open it again. */
export function StateRow({
  project,
  off,
  onAsk,
  onReopen,
}: {
  project: ProjectProgress;
  off: boolean;
  onAsk: (mark: Mark, button: HTMLElement) => void;
  onReopen: (button: HTMLElement) => void;
}) {
  const { kind, text } = STATE[project.state];
  const ask = (mark: Mark, words: string) => (
    <button
      key={mark}
      type="button"
      disabled={off}
      onClick={(e) => onAsk(mark, e.currentTarget)}
    >
      {words}
    </button>
  );
  return (
    <div>
      <dt>State</dt>
      <dd>
        <Tag kind={kind}>{text}</Tag>
        {project.error ? (
          <span>Progress not read</span>
        ) : project.state === "in_progress" ? (
          <Where project={project} />
        ) : (
          <span>{closedText(project)}</span>
        )}
      </dd>
      <dd>
        {project.mark ? (
          <button
            key="open"
            type="button"
            disabled={off}
            onClick={(e) => onReopen(e.currentTarget)}
          >
            Open again
          </button>
        ) : (
          project.state !== "done" && [
            ask("done", "Mark as done"),
            ask("stopped", "Stop the project"),
          ]
        )}
      </dd>
    </div>
  );
}

const QUESTION: Record<Mark, { title: string; act: string; next: string }> = {
  done: {
    title: "Mark the project as done?",
    act: "Mark as done",
    next: "A project that depends on it gets no warning.",
  },
  stopped: {
    title: "Stop the project?",
    act: "Stop the project",
    next: "A project that depends on it gets a warning.",
  },
};

/** The question before a mark. */
export function MarkAsk({
  mark,
  ...ask
}: {
  mark: Mark;
  busy: boolean;
  error: string;
  onAct: () => void;
  onCancel: () => void;
}) {
  const { title, act, next } = QUESTION[mark];
  return (
    <Ask title={title} act={act} holdsFocus {...ask}>
      <p>
        Its development pauses and it no longer waits on you. {next} You can
        open it again.
      </p>
    </Ask>
  );
}
