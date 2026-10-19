// registry of agent-mark animation sets. every set implements all nine states,
// the active set can be chosen globally or mixed per state (see theme.svelte.ts)

export type MarkState =
  | "idle"
  | "thinking"
  | "reading"
  | "running"
  | "reviewing"
  | "merging"
  | "waiting"
  | "done"
  | "error";

export type MarkSetId = "origami" | "slash";

export const markStates: { id: MarkState; label: string }[] = [
  { id: "idle", label: "покой" },
  { id: "thinking", label: "думает" },
  { id: "reading", label: "читает" },
  { id: "running", label: "выполняет" },
  { id: "reviewing", label: "рецензия" },
  { id: "merging", label: "слияние" },
  { id: "waiting", label: "ждёт" },
  { id: "done", label: "готово" },
  { id: "error", label: "ошибка" },
];

export const markSets: { id: MarkSetId; name: string; idea: string; physics: string; note?: string }[] = [
  { id: "origami", name: "Оригами", idea: "лист бумаги, который складывается", physics: "бумажная: сгибы через ребро, мягкая посадка", note: "лёгкая заливка граней" },
  { id: "slash", name: "Слэш", idea: "слэш из логотипа isocode/", physics: "движение пера: повороты вокруг концов штриха", note: "штрих 3px" },
];

export type MarkMix = Partial<Record<MarkState, MarkSetId>>;
