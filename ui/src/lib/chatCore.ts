// the long-lived `harness chat --events` process: ndjson events come out of its stdout, json commands go into its stdin
// (docs/UI_EVENTS.md, section 7). in a plain browser tab there is no sidecar, mocks/chat-stub.ts plays the same protocol.

import { sendCommand } from "./attachments";
import { inTauri } from "./env";
import { lineBuffer, parseStreamLine, type StreamEvent } from "./events";
import { sidecarCommand } from "./sidecar";
import { chatArgs, type ChatCore, type ChatCoreOptions } from "./chatProtocol";

export type { ChatCore, ChatCoreOptions } from "./chatProtocol";

export async function startChatCore(options: ChatCoreOptions): Promise<ChatCore> {
  if (!inTauri()) {
    const { startChatMock } = await import("../mocks/chat-stub");
    return startChatMock(options);
  }
  let closed = false;
  let stderrTail = "";
  let sawEvent = false;
  const buffer = lineBuffer((line) => {
    const parsed = parseStreamLine(line);
    if (parsed.kind === "failure") options.onFailure(parsed.error);
    else if (parsed.kind === "event") {
      sawEvent = true;
      options.onEvent(parsed.event);
    }
  });
  const cmd = await sidecarCommand(chatArgs(options));
  const finished = new Promise<void>((resolve) => {
    cmd.on("close", (data) => {
      buffer.flush();
      // a core that ended on its own before saying anything is a failure the person has to see
      if (!closed && !sawEvent && data.code !== 0 && data.code !== null) options.onFailure(stderrTail.trim().split("\n").pop() || `the chat process exited with code ${data.code}`);
      else if (!closed && sawEvent && data.code !== 0 && data.code !== null) options.onFailure(`the chat process stopped (code ${data.code})`);
      resolve();
    });
    cmd.on("error", (message) => {
      options.onFailure(String(message));
      resolve();
    });
  });
  cmd.stdout.on("data", (chunk) => buffer.push(chunk));
  cmd.stderr.on("data", (chunk) => (stderrTail = (stderrTail + chunk).slice(-2000)));
  const child = await cmd.spawn();
  const write = (command: Record<string, unknown>) => void child.write(`${JSON.stringify(command)}\n`).catch(() => undefined);
  return {
    send: (text, files, effort) => write(sendCommand(text, files, effort)),
    answer: (id, answers) => write({ cmd: "answer", id, answers }),
    compact: (focus = "") => write({ cmd: "compact", focus }),
    compactChoice: (provider, model) => write({ cmd: "compact_choice", provider, model }),
    context: () => write({ cmd: "context" }),
    slash: () => write({ cmd: "slash" }),
    files: (query) => write({ cmd: "files", query }),
    stop: () => write({ cmd: "stop" }),
    setMode: (mode) => write({ cmd: "set_mode", mode }),
    setCodeMode: (on) => write({ cmd: "set_code_mode", on }),
    async close() {
      closed = true;
      write({ cmd: "quit" });
      // the core ends on quit, kill is the backstop for a core that is stuck inside a model call
      const timer = setTimeout(() => void child.kill().catch(() => undefined), 2500);
      await finished;
      clearTimeout(timer);
    },
    finished,
  };
}
