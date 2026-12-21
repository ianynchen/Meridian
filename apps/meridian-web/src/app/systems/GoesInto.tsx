import { SystemNames } from "./SystemNames";

/** The line of the Confirm form of a module: the system that a confirm puts it into. */
export function GoesInto({
  system,
}: {
  system: Parameters<typeof SystemNames>[0]["systems"][number] | null;
}) {
  if (!system) return null;
  return (
    <div>
      <p className="hint">
        It goes into <SystemNames systems={[system]} />.
      </p>
    </div>
  );
}
