import { partName } from "../../lib/improvement";
import { textDiff } from "../../lib/textDiff";

/** The parts of the prompt that differ, each with its removed and its added words. */
export function TextDifference({
  before,
  after,
}: {
  before: Record<string, string>;
  after: Record<string, string>;
}) {
  const files = Object.keys(before);
  const same = files.filter((f) => before[f] === after[f]);
  return (
    <>
      <p className="lead">
        <del>Removed words</del> have a line through them. <ins>New words</ins>{" "}
        have a line under them.
      </p>
      {files
        .filter((f) => !same.includes(f))
        .map((file) => (
          <div key={file} className="text-part">
            <h4>{partName(file)}</h4>
            <p>
              {textDiff(before[file], after[file] ?? "").map((part, n) => {
                const Mark = part.removed ? "del" : part.added ? "ins" : "span";
                return (
                  // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one text in order
                  <Mark key={n}>
                    {Mark !== "span" && (
                      <span className="sr-only">
                        {part.removed ? "removed" : "added"}:{" "}
                      </span>
                    )}
                    {part.value}
                  </Mark>
                );
              })}
            </p>
          </div>
        ))}
      {same.length > 0 && (
        <p className="note">No change: {same.map(partName).join(", ")}.</p>
      )}
    </>
  );
}
