// fixtures for the lab gallery: realistic data plus the edge cases the brief asks for (a 40 character login,
// a 120 character path, a 2000 line ansi snippet, 100 skills, a 600 character server error, a 500 line chat,
// a 500 character memory entry, empty lists). generated lists are deterministic, no Math.random
export type DemoState = "normal" | "loading" | "empty" | "error" | "long" | "other";

export const STATES: { value: DemoState; label: string }[] = [
  { value: "normal", label: "Обычное" },
  { value: "loading", label: "Загрузка" },
  { value: "empty", label: "Пусто" },
  { value: "error", label: "Ошибка" },
  { value: "long", label: "Длинные данные" },
  { value: "other", label: "Прочее" }
];

// a fixed "now" so relative times in the fixtures read the same on every run
export const NOW = Date.UTC(2026, 9, 31, 12, 0, 0) / 1000;

export const LONG_LOGIN = "ekaterina.vasilyeva-konstantinopolskaya40";
export const LONG_PATH =
  "src/harness/integrations/providers/openai_compatible/streaming/adapters/legacy/compat/response_chunk_normalizer_v2.py";
