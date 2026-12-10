// files attached to a chat message: limits, the base64 wire form and the send command. no runtime imports, so node tests load it.
// the core checks the same limits (docs/ATTACHMENTS.md), the ui checks first so the person gets the reason before anything is read.

export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_TOTAL_BYTES = 25 * 1024 * 1024;
export const MAX_FILES = 10;

export type AttachKind = "image" | "text" | "file";

// a file the person picked: the bytes are base64 already, the preview url exists for pictures only
export interface Attached {
  id: string;
  name: string;
  mime: string;
  size: number;
  kind: AttachKind;
  data: string;
  preview?: string;
}

// what the person sees in the feed after sending, no bytes
export interface SentAttachment {
  name: string;
  size: number;
  kind: AttachKind;
  preview?: string;
}

export interface WireAttachment {
  name: string;
  mime: string;
  data: string;
}

const IMAGE_MIME = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
const TEXT_EXT = /\.(txt|md|json|ya?ml|toml|csv|log|py|ts|tsx|js|jsx|svelte|rs|c|h|go|java|sh|html|css|xml|ini|sql)$/i;

export function attachKind(mime: string, name: string): AttachKind {
  if (IMAGE_MIME.has(mime)) return "image";
  if (mime.startsWith("text/") || mime === "application/json" || TEXT_EXT.test(name)) return "text";
  return "file";
}

export const kindLabel = (kind: AttachKind): string => (kind === "image" ? "картинка" : kind === "text" ? "текст" : "файл");

export function sizeText(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} МБ`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} КБ`;
  return `${bytes} Б`;
}

export interface Candidate {
  name: string;
  size: number;
}

// which of the new files fit next to the ones already attached; every refusal has a reason in russian
export function checkAdd(current: Candidate[], incoming: Candidate[]): { accepted: number[]; errors: string[] } {
  const accepted: number[] = [];
  const errors: string[] = [];
  let count = current.length;
  let total = current.reduce((sum, f) => sum + f.size, 0);
  incoming.forEach((file, i) => {
    if (file.size > MAX_FILE_BYTES) errors.push(`«${file.name}» весит ${sizeText(file.size)}, лимит на файл ${sizeText(MAX_FILE_BYTES)}`);
    else if (count >= MAX_FILES) errors.push(`«${file.name}» не добавлен: не больше ${MAX_FILES} файлов в сообщении`);
    else if (total + file.size > MAX_TOTAL_BYTES) errors.push(`«${file.name}» не добавлен: вместе не больше ${sizeText(MAX_TOTAL_BYTES)}`);
    else {
      accepted.push(i);
      count += 1;
      total += file.size;
    }
  });
  return { accepted, errors };
}

// btoa in slices: one spread of a 10 MB array would overflow the call stack
export function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) binary += String.fromCharCode(...bytes.subarray(i, i + step));
  return btoa(binary);
}

// a pasted picture has the name "image.png" in every browser, the time makes the names differ
export function pastedName(mime: string, at: Date): string {
  const ext = mime.split("/")[1]?.replace("jpeg", "jpg") || "png";
  const p = (n: number) => String(n).padStart(2, "0");
  return `снимок-${at.getFullYear()}${p(at.getMonth() + 1)}${p(at.getDate())}-${p(at.getHours())}${p(at.getMinutes())}${p(at.getSeconds())}.${ext}`;
}

export async function readAttached(file: File, id: string, makePreview?: (file: File) => string): Promise<Attached> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const mime = file.type || "application/octet-stream";
  const kind = attachKind(mime, file.name);
  return { id, name: file.name, mime, size: bytes.length, kind, data: bytesToBase64(bytes), preview: kind === "image" ? makePreview?.(file) : undefined };
}

export const toWire = (files: Attached[]): WireAttachment[] => files.map((f) => ({ name: f.name, mime: f.mime, data: f.data }));

export const toSent = (files: Attached[]): SentAttachment[] => files.map((f) => ({ name: f.name, size: f.size, kind: f.kind, preview: f.preview }));

// the stdin command of `harness chat --events`; without files it is the old two-field form
export function sendCommand(text: string, files: Attached[] = [], effort?: string): Record<string, unknown> {
  const command: Record<string, unknown> = { cmd: "send", text };
  if (files.length) command["attachments"] = toWire(files);
  // reasoning effort rides along with the message, the core keeps it for the next turns
  if (effort) command["effort"] = effort;
  return command;
}

// the same limits on the wire form, for the browser mock that stands in for the core
export function wireProblem(items: { data: string }[]): string {
  if (items.length > MAX_FILES) return `слишком много вложений: ${items.length}, не больше ${MAX_FILES}`;
  let total = 0;
  for (const item of items) {
    const size = Math.floor((item.data.length * 3) / 4);
    if (size > MAX_FILE_BYTES) return `файл весит ${sizeText(size)}, лимит на файл ${sizeText(MAX_FILE_BYTES)}`;
    total += size;
  }
  return total > MAX_TOTAL_BYTES ? `вложения вместе больше ${sizeText(MAX_TOTAL_BYTES)}` : "";
}
