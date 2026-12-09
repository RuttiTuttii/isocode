// stroke icons on a 16px grid, drawn by Icon.svelte with stroke: currentColor, width 1.5, round caps.
// each entry is a list of svg path "d" strings; circles are written as arcs so everything stays a path
const c = (x: number, y: number, r: number) => `M${x - r} ${y}a${r} ${r} 0 1 0 ${r * 2} 0a${r} ${r} 0 1 0 ${-r * 2} 0`;

export const icons = {
  check: ["M3.5 8.5l3 3 6-7"],
  x: ["M4.5 4.5l7 7M11.5 4.5l-7 7"],
  plus: ["M8 3.5v9M3.5 8h9"],
  paperclip: ["M12.5 7.5l-4.6 4.6a2.4 2.4 0 0 1-3.4-3.4l5-5a1.6 1.6 0 0 1 2.3 2.3l-5 5a.8.8 0 0 1-1.1-1.1l4.4-4.4"],
  image: ["M2.5 3.5h11v9h-11z", c(6, 6.8, 1.1), "M2.5 11.5l3.5-3 3 2.5 2-1.5 2.5 2"],
  minus: ["M3.5 8h9"],
  "chevron-right": ["M6.5 4l4 4-4 4"],
  "chevron-down": ["M4 6.5l4 4 4-4"],
  "chevron-up": ["M4 9.5l4-4 4 4"],
  "arrow-up": ["M8 12.5v-9M4.5 7L8 3.5 11.5 7"],
  "arrow-down": ["M8 3.5v9M4.5 9L8 12.5 11.5 9"],
  "arrow-right": ["M3.5 8h9M9 4.5L12.5 8 9 11.5"],
  "arrow-left": ["M12.5 8h-9M7 4.5L3.5 8 7 11.5"],
  "to-end": ["M8 3v8M4.5 7.5L8 11l3.5-3.5M4 13.5h8"],
  copy: ["M5.5 5.5V4a1.5 1.5 0 0 1 1.5-1.5h5A1.5 1.5 0 0 1 13.5 4v5a1.5 1.5 0 0 1-1.5 1.5h-1.5", "M2.5 7A1.5 1.5 0 0 1 4 5.5h5A1.5 1.5 0 0 1 10.5 7v5A1.5 1.5 0 0 1 9 13.5H4A1.5 1.5 0 0 1 2.5 12z"],
  trash: ["M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.1a1 1 0 0 0 1 .9h3.8a1 1 0 0 0 1-.9l.6-8.1M7 7v4M9 7v4"],
  pencil: ["M10.5 3l2.5 2.5-7 7-3.2.7.7-3.2z", "M9 4.5L11.5 7"],
  search: [c(7, 7, 4), "M10 10l3.5 3.5"],
  sort: ["M5 3.5v9M2.5 10L5 12.5 7.5 10", "M11 12.5v-9M8.5 6L11 3.5 13.5 6"],
  filter: ["M2.5 4h11M4.5 8h7M6.5 12h3"],
  shield: ["M8 2l5 2v3.5c0 3-2.1 5.4-5 6.5-2.9-1.1-5-3.5-5-6.5V4z"],
  terminal: ["M2.5 3.5h11v9h-11z", "M5 6.5l2 1.5-2 1.5M8.5 10h2.5"],
  file: ["M4 2.5h5l3 3v8H4z", "M9 2.5v3h3"],
  "file-plus": ["M4 2.5h5l3 3v8H4z", "M9 2.5v3h3", "M8 7.5v4M6 9.5h4"],
  "file-cut": ["M4 2.5h5l3 3v8H4z", "M9 2.5v3h3", "M6 8h4M6 10.5h2.5"],
  archive: ["M3 3.5h10v3H3z", "M4 6.5v6h8v-6", "M6.5 9h3"],
  folder: ["M2 4.5A1 1 0 0 1 3 3.5h3l1.5 1.5H13a1 1 0 0 1 1 1V12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z"],
  diff: ["M5 2.5v6M2 5.5h6M8 11h6", "M3 13.5h10"],
  output: ["M3 4h10M3 7h10M3 10h6M3 13h4"],
  refresh: ["M13 8a5 5 0 1 1-1.5-3.6", "M13 3v2.5h-2.5"],
  open: ["M9 3h4v4M13 3L7.5 8.5", "M11.5 9.5V12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5.5a1 1 0 0 1 1-1h2.5"],
  more: ["M3.75 8h.01M8 8h.01M12.25 8h.01"],
  stop: ["M5 5h6v6H5z"],
  memory: ["M5.5 13.5V12A4.5 4.5 0 1 1 12 8v1.5l1 1.5h-1V12a1.5 1.5 0 0 1-1.5 1.5", "M7 6.5a1.5 1.5 0 0 1 3 0c0 1-1.5 1.2-1.5 2.3"],
  skill: ["M8.5 2L4 9h4l-.5 5L12 7H8z"],
  checkpoint: ["M4 13.5V2.5", "M4 3h7.5l-1.5 2.5 1.5 2.5H4"],
  info: [c(8, 8, 5.5), "M8 7.5v3.5M8 5h.01"],
  warn: ["M8 2.5l6 10.5H2z", "M8 6.5v3M8 11.3h.01"],
  alert: [c(8, 8, 5.5), "M8 5v3.5M8 11h.01"],
  user: [c(8, 5.5, 2.5), "M3 13.5c.6-2.5 2.6-4 5-4s4.4 1.5 5 4"],
  users: [c(6, 5.5, 2.2), "M1.8 13c.5-2.2 2.2-3.5 4.2-3.5s3.7 1.3 4.2 3.5", "M10.5 3.5a2.2 2.2 0 0 1 0 4.2M11.5 9.6c1.3.4 2.3 1.6 2.7 3.4"],
  lock: ["M4 7.5h8v6H4z", "M5.5 7.5V5.5a2.5 2.5 0 0 1 5 0v2"],
  key: [c(5.5, 10.5, 2.5), "M7.3 8.7L13 3M11 5l1.5 1.5M9.5 6.5L11 8"],
  wrench: ["M10.5 2.5a3 3 0 0 0-2.9 3.9L3 11a1.4 1.4 0 0 0 2 2l4.6-4.6a3 3 0 0 0 3.9-2.9l-1.8 1.8-1.7-.3-.3-1.7z"],
  clock: [c(8, 8, 5.5), "M8 5v3l2 1.5"],
  quote: ["M3 9.5c0-2.5 1-4 3-4.5M3 9.5h2.5V12H3zM9 9.5c0-2.5 1-4 3-4.5M9 9.5h2.5V12H9z"],
  comment: ["M3 3.5h10v7H7l-3 2.5v-2.5H3z"],
  send: ["M8 13V3.5M4 7.5L8 3.5l4 4"],
  ticket: ["M2.5 4.5h11v2a1.5 1.5 0 0 0 0 3v2h-11v-2a1.5 1.5 0 0 0 0-3z", "M9.5 5v6"],
  bug: ["M5.5 6.5a2.5 2.5 0 0 1 5 0V10a2.5 2.5 0 0 1-5 0z", "M6.5 4.3L5.5 3M9.5 4.3l1-1.3M2.5 8h3M10.5 8h3M3 12l2.5-1M13 12l-2.5-1"],
  help: [c(8, 8, 5.5), "M6.3 6.3a1.8 1.8 0 0 1 3.5.5c0 1.2-1.8 1.4-1.8 2.6M8 11.3h.01"],
  collapse: ["M4.5 10l3.5-3.5 3.5 3.5"],
  expand: ["M4.5 6l3.5 3.5 3.5-3.5"],
  dot: [c(8, 8, 1)],
  back: ["M10 3.5L5.5 8l4.5 4.5"],
  spark: ["M8 2.5v3M8 10.5v3M2.5 8h3M10.5 8h3M4.3 4.3l1.8 1.8M9.9 9.9l1.8 1.8M11.7 4.3L9.9 6.1M6.1 9.9l-1.8 1.8"],
  plug: ["M6 2.5v3M10 2.5v3M4.5 5.5h7V8a3.5 3.5 0 0 1-7 0z", "M8 11.5v2"],
  grep: ["M2.5 4h6M2.5 7h4M2.5 10h3", c(10.5, 9.5, 2.5), "M12.3 11.3l1.7 1.7"],
  git: [c(4.5, 4, 1.5), c(4.5, 12, 1.5), c(11.5, 6, 1.5), "M4.5 5.5v5M11.5 7.5c0 2-2 2.5-5.5 3.5"]
} as const;

export type IconName = keyof typeof icons;

// tool name -> icon, unknown tools get the wrench
export function toolIcon(tool: string): IconName {
  if (tool.includes("delete")) return "trash";
  if (tool.includes("move")) return "arrow-right";
  if (tool.includes("patch")) return "diff";
  if (tool.includes("diagnostic")) return "bug";
  if (tool.startsWith("todo")) return "check";
  if (tool.includes("grep") || tool.includes("search") || tool.includes("glob")) return "grep";
  if (tool.startsWith("git")) return "git";
  if (tool.includes("edit") || tool.includes("write")) return "pencil";
  if (tool.includes("read") || tool.includes("open")) return "file";
  if (tool.includes("bash") || tool.includes("run") || tool.includes("exec") || tool.includes("job")) return "terminal";
  if (tool.includes("mcp")) return "plug";
  if (tool.includes("skill")) return "skill";
  if (tool.includes("remember") || tool.includes("memory")) return "memory";
  return "wrench";
}
