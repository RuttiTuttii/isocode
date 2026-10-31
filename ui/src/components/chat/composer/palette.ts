// shared bits of the "/" and "@" palettes
export interface Row<V> {
  id: string;
  group: string;
  item: V;
  disabled?: boolean;
}

// split a label around the first case-insensitive match, for <mark> without {@html}
export function splitMatch(text: string, query: string): [string, string, string] {
  const q = query.trim().toLowerCase();
  const at = q ? text.toLowerCase().indexOf(q) : -1;
  if (at < 0) return [text, "", ""];
  return [text.slice(0, at), text.slice(at, at + q.length), text.slice(at + q.length)];
}
