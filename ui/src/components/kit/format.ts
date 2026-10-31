// russian number, size and time formatting shared by the new screens. spaces inside numbers are non-breaking
const NB = " ";
const int = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 });
const one = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

// 1720 -> "1 720"
export function fmtInt(n: number): string {
  return int.format(Math.round(n)).replace(/\s/g, NB);
}

// 43600 -> "43,6 тыс.", 1000000 -> "1 млн", small numbers stay whole
export function fmtK(n: number): string {
  const a = Math.abs(n);
  if (a >= 1_000_000) return `${one.format(n / 1_000_000).replace(/\s/g, NB)}${NB}млн`;
  if (a >= 10_000) return `${one.format(n / 1000).replace(/\s/g, NB)}${NB}тыс.`;
  return fmtInt(n);
}

// "~240 ток."
export function fmtTok(n: number): string {
  return `~${fmtInt(n)}${NB}ток.`;
}

export function fmtBytes(b: number): string {
  if (b < 1024) return `${b}${NB}Б`;
  if (b < 1024 * 1024) return `${one.format(b / 1024)}${NB}КБ`;
  return `${one.format(b / 1024 / 1024)}${NB}МБ`;
}

// seconds of a run: "0,4 с", "12 с", "2 мин 5 с"
export function fmtSec(s: number): string {
  if (s < 10) return `${one.format(s)}${NB}с`;
  if (s < 60) return `${Math.round(s)}${NB}с`;
  const m = Math.floor(s / 60);
  return `${m}${NB}мин ${Math.round(s % 60)}${NB}с`;
}

// russian plural: plural(5, "сообщение", "сообщения", "сообщений")
export function plural(n: number, a: string, b: string, c: string): string {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return a;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return b;
  return c;
}

const months = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

// unix seconds -> "31 окт 2026"
export function fmtDate(unix: number): string {
  const d = new Date(unix * 1000);
  return `${d.getDate()}${NB}${months[d.getMonth()]}${NB}${d.getFullYear()}`;
}

// unix seconds -> "5 мин назад", "вчера", "3 дн. назад", then the date. now is passed in for fixtures and tests
export function fmtAgo(unix: number, now = Date.now() / 1000): string {
  const s = Math.max(0, now - unix);
  if (s < 60) return "только что";
  if (s < 3600) return `${Math.floor(s / 60)}${NB}мин назад`;
  if (s < 86400) return `${Math.floor(s / 3600)}${NB}ч назад`;
  if (s < 172800) return "вчера";
  if (s < 7 * 86400) return `${Math.floor(s / 86400)}${NB}дн. назад`;
  return fmtDate(unix);
}

// sqlite utc text "2026-10-31 11:33:02" -> "31 окт, 14:33" in local time
export function fmtStamp(utc: string): string {
  const d = new Date(utc.replace(" ", "T") + "Z");
  if (Number.isNaN(d.getTime())) return utc;
  const hh = String(d.getHours()).padStart(2, "0"), mm = String(d.getMinutes()).padStart(2, "0");
  return `${d.getDate()}${NB}${months[d.getMonth()]}, ${hh}:${mm}`;
}

// cut the middle of a long path: "src/very/long/…/file.ts"
export function midTrim(s: string, max = 42): string {
  if (s.length <= max) return s;
  const head = Math.ceil((max - 1) * 0.45), tail = max - 1 - head;
  return `${s.slice(0, head)}…${s.slice(s.length - tail)}`;
}
