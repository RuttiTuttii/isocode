// split one line of arguments the way a shell would for the simple cases: spaces separate, "double" and 'single'
// quotes group, a backslash escapes the next character outside single quotes. no variables, globs or pipes
export function splitArgs(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let has = false; // an empty "" still counts as an argument
  let quote: '"' | "'" | null = null;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]!;
    if (quote) {
      if (ch === quote) quote = null;
      else if (ch === "\\" && quote === '"' && i + 1 < line.length) cur += line[++i];
      else cur += ch;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
      has = true;
    } else if (ch === "\\" && i + 1 < line.length) {
      cur += line[++i];
      has = true;
    } else if (/\s/.test(ch)) {
      if (has || cur) out.push(cur);
      cur = "";
      has = false;
    } else {
      cur += ch;
    }
  }
  if (has || cur) out.push(cur);
  return out;
}

// the reverse, for the "будет запущено" preview: quote what would split or confuse
export function joinArgs(args: string[]): string {
  return args.map((a) => (a === "" || /[\s"'\\$`]/.test(a) ? `'${a.replace(/'/g, "'\\''")}'` : a)).join(" ");
}
