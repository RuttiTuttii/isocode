// agent mark states. one glyph family (the slash), nine statuses

export type MarkState =
  | "idle"
  | "thinking"
  | "reading"
  | "running"
  | "reviewing"
  | "calling"
  | "merging"
  | "waiting"
  | "done"
  | "error";

export const markStates: { id: MarkState; label: string; note: string }[] = [
  { id: "idle", label: "покой", note: "слэш покачивается" },
  { id: "thinking", label: "думает", note: "поворот шагами по 45°" },
  { id: "reading", label: "читает", note: "слэш скользит по строке" },
  { id: "running", label: "выполняет", note: "приглашение и растущий курсор" },
  { id: "reviewing", label: "рецензия", note: "пометки на полях" },
  { id: "calling", label: "вызов инструмента", note: "точка уходит к приёмнику и возвращается" },
  { id: "merging", label: "слияние", note: "два слэша смыкаются и размыкаются" },
  { id: "waiting", label: "ждёт ввода", note: "слэш мигает как каретка" },
  { id: "done", label: "готово", note: "слэш раскрывается в галочку" },
  { id: "error", label: "ошибка", note: "слэш пересекается в крест" },
];
