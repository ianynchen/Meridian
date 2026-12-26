/** The dash of an empty cell, and what a screen reader says for it. */
export const None = ({ said }: { said: string }) => (
  <>
    <span aria-hidden="true">–</span>
    <span className="sr-only">{said}</span>
  </>
);
