// model catalog for the picker. demo values until the provider gateway exposes the real list

export interface ModelInfo {
  id: string;
  name: string;
  blurb: string;
  window: number;
  local?: boolean;
}

export const models: ModelInfo[] = [
  { id: "fable-5-1", name: "Fable 5.1", blurb: "самая сильная, для сложных задач", window: 1_000_000 },
  { id: "opus-5-5", name: "Opus 5.5", blurb: "точная, для кода и ревью", window: 200_000 },
  { id: "sonnet-5-5", name: "Sonnet 5.5", blurb: "быстрая и сбалансированная", window: 200_000 },
  { id: "haiku-5-5", name: "Haiku 5.5", blurb: "мгновенная, для рутины", window: 200_000 },
  { id: "qwen-local", name: "qwen3-coder", blurb: "локально через Ollama, без сети", window: 32_000, local: true },
];

export const efforts = [
  { id: "low", label: "низкий", hint: "быстро, без долгих раздумий" },
  { id: "medium", label: "средний", hint: "баланс скорости и глубины" },
  { id: "high", label: "высокий", hint: "дольше думает, меньше ошибок" },
  { id: "max", label: "максимум", hint: "самое глубокое рассуждение" },
] as const;
