// what the workspace can search, gathered from what it already holds: the chat turns of the open task
// (replies, commands, diff files). no new core call. pure: the clock and the "first seen" memory come from outside.

import type { Block, DelegationBlock, DiffBlock, TerminalBlock, Turn } from "./chat";
import type { Author, CommandEntry, FileEntry, MessageEntry } from "./search";

export interface TurnCorpus {
  messages: MessageEntry[];
  files: FileEntry[];
  commands: CommandEntry[];
}

const AGENT_AUTHOR: Record<DelegationBlock["agent"], Author> = { worker: "worker", reviewer: "reviewer", clarifier: "refiner" };

// the turns carry no timestamps: a block gets the time it was first seen, `seen` remembers it between calls
export function corpusFromTurns(turns: Turn[], taskId: string, now: number, seen: Map<string, number>): TurnCorpus {
  const out: TurnCorpus = { messages: [], files: [], commands: [] };
  const stamp = (id: string) => {
    const known = seen.get(id);
    if (known !== undefined) return known;
    seen.set(id, now);
    return now;
  };

  const walk = (blocks: Block[], author: Author, turnId: string) => {
    for (const block of blocks) {
      switch (block.kind) {
        case "text":
          if (block.text.trim()) out.messages.push({ id: block.id, taskId, author, text: block.text, at: stamp(block.id), anchor: turnId });
          break;
        case "choice":
          out.messages.push({ id: block.id, taskId, author, text: block.question, at: stamp(block.id), anchor: turnId });
          break;
        case "terminal":
          out.commands.push({
            id: block.id, taskId, command: block.command, author,
            exitCode: block.status === "running" ? null : block.exitCode,
            durationMs: Math.round(block.seconds * 1000), at: stamp(block.id), anchor: block.id,
          });
          break;
        case "diff":
          for (const file of block.files) {
            out.files.push({ id: `${block.id}:${file.path}`, taskId, path: file.path, add: file.add, del: file.del, at: stamp(block.id), anchor: block.id });
          }
          break;
        case "delegation":
          walk(block.blocks, AGENT_AUTHOR[block.agent], turnId);
          break;
        default:
          break;
      }
    }
  };

  for (const turn of turns) {
    if (turn.role === "user") out.messages.push({ id: turn.id, taskId, author: "user", text: turn.text, at: stamp(turn.id), anchor: turn.id });
    else walk(turn.blocks, "orchestrator", turn.id);
  }
  return out;
}

// the block a result points at, for the side panel
export function findBlock(turns: Turn[], id: string): TerminalBlock | DiffBlock | null {
  const visit = (blocks: Block[]): TerminalBlock | DiffBlock | null => {
    for (const block of blocks) {
      if ((block.kind === "terminal" || block.kind === "diff") && block.id === id) return block;
      if (block.kind === "delegation") {
        const inner = visit(block.blocks);
        if (inner) return inner;
      }
    }
    return null;
  };
  for (const turn of turns) {
    if (turn.role !== "agent") continue;
    const found = visit(turn.blocks);
    if (found) return found;
  }
  return null;
}
