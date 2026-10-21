// where the palette asks for dialogs, diff files and terminal commands. one async function per group, so the palette
// shows the loading and error states of a real source. today it searches the corpus the workspace holds; the core has
// no search command yet (docs/design/guest-search/SPEC.md "search(req)"), a core-backed source would replace `localSource`.
//
// browser dev only, from the address: #/?searchdelay=600 makes every group answer slowly (loading state),
// #/?searcherror=messages fails a group (error state), #/?searcherror=messages:once fails its first call only

import { searchGroup, type Corpus, type GroupKind, type GroupResult, type ParsedQuery } from "./search";

export type GroupSource = (kind: Exclude<GroupKind, "tasks">, query: ParsedQuery, limit: number) => Promise<GroupResult>;

export function localSource(read: () => Corpus): GroupSource {
  return async (kind, query, limit) => searchGroup(kind, read(), query, limit);
}

interface Debug {
  delay: number;
  fail: Map<string, boolean>;
}

function readDebug(): Debug {
  const out: Debug = { delay: 0, fail: new Map() };
  if (typeof location === "undefined") return out;
  const params = new URLSearchParams(location.hash.split("?")[1] ?? "");
  out.delay = Math.min(5000, Math.max(0, Number(params.get("searchdelay")) || 0));
  for (const entry of (params.get("searcherror") ?? "").split(",")) {
    const [name, flag] = entry.split(":");
    if (name) out.fail.set(name, flag === "once");
  }
  return out;
}

// wraps a source with the address flags above; without flags it is the source itself
export function withDebug(source: GroupSource): GroupSource {
  const debug = readDebug();
  if (!debug.delay && !debug.fail.size) return source;
  const failed = new Set<string>();
  return async (kind, query, limit) => {
    if (debug.delay) await new Promise((resolve) => setTimeout(resolve, debug.delay));
    const once = debug.fail.get(kind);
    if (once !== undefined && !(once && failed.has(kind))) {
      failed.add(kind);
      throw new Error("search index is busy, retry later");
    }
    return source(kind, query, limit);
  };
}
