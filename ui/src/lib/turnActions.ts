// what the buttons under an answer work with: the answer as markdown and the message that a retry sends again.
// pure logic, so the node tests cover it without the components
import type { Block, Turn } from "./chat";

// the answer is the text blocks of the turn in order; sub-agents and scripts keep their own text inside their blocks
export function answerMarkdown(blocks: Block[]): string {
  return blocks
    .flatMap((b) => (b.kind === "text" ? [b.text.trim()] : []))
    .filter((text) => text !== "")
    .join("\n\n");
}

// the last message of the person as plain text; null when it has no text (files alone are not sent again)
export function lastUserText(turns: Turn[]): string | null {
  for (let i = turns.length - 1; i >= 0; i--) {
    const turn = turns[i];
    if (turn?.role === "user") return turn.text.trim() || null;
  }
  return null;
}
