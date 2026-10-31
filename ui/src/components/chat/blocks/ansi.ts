// a small, safe reader of ANSI SGR escapes. it never produces html: the output is plain text runs with a color
// name from the --term-* palette plus bold, dim, italic and underline flags. other escape sequences are dropped
export type AnsiColor = "fg" | "dim" | "err" | "ok" | "warn" | "info" | "prompt";

export interface AnsiRun {
  text: string;
  color: AnsiColor | null; // null keeps the panel default
  bold: boolean;
  dim: boolean;
  italic: boolean;
  underline: boolean;
}

interface Style {
  color: AnsiColor | null;
  bold: boolean;
  dim: boolean;
  italic: boolean;
  underline: boolean;
}

const BASE: Style = { color: null, bold: false, dim: false, italic: false, underline: false };

// 8 basic colors folded onto the terminal tokens; bright variants share them
const PALETTE: AnsiColor[] = ["dim", "err", "ok", "warn", "info", "prompt", "info", "fg"];

// CSI ... final byte, or OSC ... BEL/ST, or a lone ESC with one char
// eslint-disable-next-line no-control-regex
const ESC = /\x1b(?:\[([0-9;:?]*)([@-~])|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])/g;

function applySgr(style: Style, params: string): Style {
  const s = { ...style };
  const codes = params === "" ? [0] : params.split(/[;:]/).map((p) => (p === "" ? 0 : Number(p)));
  for (let i = 0; i < codes.length; i++) {
    const c = codes[i]!;
    if (c === 0) Object.assign(s, BASE);
    else if (c === 1) s.bold = true;
    else if (c === 2) s.dim = true;
    else if (c === 3) s.italic = true;
    else if (c === 4) s.underline = true;
    else if (c === 22) s.bold = s.dim = false;
    else if (c === 23) s.italic = false;
    else if (c === 24) s.underline = false;
    else if (c >= 30 && c <= 37) s.color = PALETTE[c - 30] ?? null;
    else if (c >= 90 && c <= 97) s.color = PALETTE[c - 90] ?? null;
    else if (c === 39) s.color = null;
    // extended colors (38;5;n and 38;2;r;g;b, same for 48) are skipped with their arguments, the palette stays ours
    else if (c === 38 || c === 48) i += codes[i + 1] === 5 ? 2 : codes[i + 1] === 2 ? 4 : 1;
  }
  return s;
}

// parse many lines at once: the style carries over line ends, the way a terminal keeps it
export function parseAnsi(lines: string[]): AnsiRun[][] {
  let style: Style = { ...BASE };
  const out: AnsiRun[][] = [];
  for (const line of lines) {
    const runs: AnsiRun[] = [];
    let last = 0;
    const push = (text: string) => {
      if (text) runs.push({ text, ...style });
    };
    ESC.lastIndex = 0;
    for (let m = ESC.exec(line); m; m = ESC.exec(line)) {
      push(line.slice(last, m.index));
      if (m[2] === "m") style = applySgr(style, m[1] ?? "");
      last = ESC.lastIndex;
    }
    push(line.slice(last));
    out.push(runs);
  }
  return out;
}

// the same text without any escapes, for copy and search
export function stripAnsi(s: string): string {
  ESC.lastIndex = 0;
  return s.replace(ESC, "");
}
