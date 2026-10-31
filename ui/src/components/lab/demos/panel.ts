// which sub-panel a demo opens first: ?p= in the lab address, so a screenshot can point at one
export function panelFromQuery<T extends string>(all: readonly T[], fallback: T): T {
  const p = new URLSearchParams(location.hash.split("?")[1] ?? "").get("p");
  return all.includes(p as T) ? (p as T) : fallback;
}
