// calls of the one-shot core commands behind the new settings screens and the admin panel: memory, skills, mcp, chats, the model for summaries
// and the administration of accounts and tickets (docs/API_CONTRACT.md). every call goes through the sidecar helpers of api.ts. a plain browser
// tab has no sidecar: mocks/core-stub.ts answers in the same wire shapes (never inside the app, where a failing sidecar is a failure the person sees)

import { execSidecar } from "./api";
import { inTauri } from "./env";
import {
  args, mergeMcp, parseChatHits, parseChatList, parseChatShow, parseCompactModel, parseMcpCatalog, parseMcpCheck, parseMcpConfig, parseMcpImport, parseMemoryEntry, parseMemoryList,
  parseSkillList, parseSkillShow, parseTempPassword, parseTicket, parseTickets, parseUsers, type Failed, type Result, type Wire,
} from "./coreWire";
import type { MemoryScope, McpServerRow, TicketStatus } from "./uiTypes";

export async function exec(argv: string[], waitMs = 260): Promise<Wire> {
  if (!inTauri()) {
    const { mockCore } = await import("../mocks/core-stub");
    // a real call takes a moment, the screens must show their waiting state in the preview too
    await new Promise((resolve) => setTimeout(resolve, waitMs));
    return mockCore(argv);
  }
  try {
    return await execSidecar(argv);
  } catch (err) {
    return { ok: false, reason: "core_error", error: err instanceof Error ? err.message : String(err) };
  }
}

const done = (wire: Wire): Result<object> => (wire.ok === true ? { ok: true } : { ok: false, error: String(wire["error"] ?? "Ядро не ответило"), reason: String(wire["reason"] ?? wire["code"] ?? "core_error") });

// ---- memory
export const memoryList = async (root: string) => parseMemoryList(await exec(args.memoryList(root)));
export const memoryAdd = async (root: string, scope: MemoryScope, text: string) => parseMemoryEntry(await exec(args.memoryAdd(root, scope, text)));
export const memoryEdit = async (root: string, id: string, text: string) => parseMemoryEntry(await exec(args.memoryEdit(root, id, text)));
export const memoryToggle = async (root: string, id: string, on: boolean) => parseMemoryEntry(await exec(args.memoryToggle(root, id, on)));
export const memoryRemove = async (root: string, id: string) => done(await exec(args.memoryRemove(root, id)));

// ---- skills
export const skillList = async (root: string) => parseSkillList(await exec(args.skillList(root)));
export const skillCheck = async (root: string) => parseSkillList(await exec(args.skillCheck(root)));
export const skillShow = async (root: string, name: string) => parseSkillShow(await exec(args.skillShow(root, name)));
export const skillToggle = async (root: string, name: string, on: boolean) => done(await exec(args.skillToggle(root, name, on)));

// ---- mcp: the config (nothing is started) and the check (every enabled server starts once) are two calls, the screen shows the config at once
export async function mcpServers(probe: boolean): Promise<Result<{ servers: McpServerRow[] }>> {
  const config = parseMcpConfig(await exec(args.mcpList()));
  if (!config.ok) return config;
  const check: McpServerRow[] = [];
  if (probe) {
    const checked = parseMcpCheck(await exec(args.mcpCheck()));
    // exit 1 for a server that is down still prints the rows, so a failure here is only an unreadable answer
    if (checked.ok) check.push(...checked.servers);
  }
  return { ok: true, servers: mergeMcp(config.servers, check) };
}
export const mcpAdd = async (name: string, command: string, cmdArgs: string[], env: { key: string; value: string }[], timeout: number) =>
  done(await exec(args.mcpAdd(name, command, cmdArgs, env, timeout)));
export const mcpAddHttp = async (name: string, url: string, headers: { key: string; value: string }[], timeout: number) =>
  done(await exec(args.mcpAddHttp(name, url, headers, timeout)));
export const mcpCatalog = async () => parseMcpCatalog(await exec(args.mcpCatalog()));
export const mcpAddCatalog = async (id: string) => done(await exec(args.mcpAddCatalog(id)));
// a dry run writes nothing; the real run is the same call without it
export const mcpImport = async (source: "claude" | "codex", dryRun: boolean) => parseMcpImport(await exec(args.mcpImport(source, dryRun)));
export const mcpRemove = async (name: string) => done(await exec(args.mcpRemove(name)));
export const mcpToggle = async (name: string, on: boolean) => done(await exec(args.mcpToggle(name, on)));

// ---- chats
export const chatsList = async (root: string) => parseChatList(await exec(args.chatsList(root)));
export const chatsSearch = async (root: string, query: string) => parseChatHits(await exec(args.chatsSearch(root, query)));
export const chatsShow = async (root: string, id: string, from = 1, to = 400) => parseChatShow(await exec(args.chatsShow(root, id, from, to)));
export const chatsRemove = async (root: string, id: string) => done(await exec(args.chatsRemove(root, id)));

// ---- the model for summaries
export const compactModelGet = async () => parseCompactModel(await exec(args.compactModelGet()));
export const compactModelSet = async (provider: string, model: string) => parseCompactModel(await exec(args.compactModelSet(provider, model)));
export const compactModelClear = async () => parseCompactModel(await exec(args.compactModelClear()));

// ---- administration, the session of the signed-in account is used by the core, a user session gets `forbidden`
export const adminUsers = async (root: string) => parseUsers(await exec(args.adminUsers(root)));
export const adminRole = async (root: string, id: string, role: "user" | "admin") => done(await exec(args.adminRole(root, id, role)));
export const adminDisable = async (root: string, id: string, disabled: boolean) => done(await exec(args.adminDisable(root, id, disabled)));
export const adminReset = async (root: string, id: string) => parseTempPassword(await exec(args.adminReset(root, id)));
export const adminTickets = async (root: string, status: TicketStatus | "all", kind: string, limit = 50, offset = 0) =>
  parseTickets(await exec(args.adminTickets(root, status, kind, limit, offset)));
export const adminTicket = async (root: string, id: number) => parseTicket(await exec(args.adminTicket(root, id)));
export const adminComment = async (root: string, id: number, body: string) => done(await exec(args.adminComment(root, id, body)));
export const adminStatus = async (root: string, id: number, status: TicketStatus) => done(await exec(args.adminStatus(root, id, status)));

export type { Failed, Result };
