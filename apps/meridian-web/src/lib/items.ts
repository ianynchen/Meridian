/** Whether Accept shows on an open item. A comment is closed another way; a question is
 * accepted once the owner has replied (replies[0] is the item text) or when it is
 * reopened or the list "The agent's calls". The server checks the same rule. */
export function canAccept(item: {
  kind: string;
  reopened: boolean;
  item_class?: string | null;
  replies: string[];
}): boolean {
  if (item.kind === "comment") return false;
  return (
    item.kind !== "question" ||
    item.reopened ||
    item.item_class === "agent-calls" ||
    item.replies.length > 1
  );
}
