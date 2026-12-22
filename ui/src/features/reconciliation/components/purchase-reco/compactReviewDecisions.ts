export type CompactSelection = {
  mode: "none" | "all" | "predicate";
  predicate?: "same_date" | "same_invoice_value" | "same_date_and_invoice_value";
  include: Set<string>;
  exclude: Set<string>;
};

export type CompactSelectionPayload = {
  mode: "none" | "all" | "predicate";
  predicate?: "same_date" | "same_invoice_value" | "same_date_and_invoice_value";
  include: string[];
  exclude: string[];
};

export function emptySelection(): CompactSelection {
  return { mode: "none", include: new Set(), exclude: new Set() };
}

export function allSelection(): CompactSelection {
  return { mode: "all", include: new Set(), exclude: new Set() };
}

export function deserializeCompactSelection(value: unknown): CompactSelection {
  if (!value || typeof value !== "object") return emptySelection();
  const candidate = value as Partial<CompactSelectionPayload>;
  const mode = candidate.mode === "all" || candidate.mode === "predicate" ? candidate.mode : "none";
  const predicate = candidate.predicate === "same_date"
    || candidate.predicate === "same_invoice_value"
    || candidate.predicate === "same_date_and_invoice_value"
    ? candidate.predicate
    : undefined;
  return {
    mode,
    predicate,
    include: new Set(Array.isArray(candidate.include) ? candidate.include.map(String) : []),
    exclude: new Set(Array.isArray(candidate.exclude) ? candidate.exclude.map(String) : []),
  };
}

export function isCompactSelected(
  selection: CompactSelection,
  key: string | number,
  predicateMatch = false,
): boolean {
  const normalized = String(key);
  if (selection.exclude.has(normalized)) return false;
  if (selection.include.has(normalized)) return true;
  return selection.mode === "all" || (selection.mode === "predicate" && predicateMatch);
}

export function toggleCompactSelection(
  selection: CompactSelection,
  key: string | number,
  predicateMatch = false,
): CompactSelection {
  const normalized = String(key);
  const include = new Set(selection.include);
  const exclude = new Set(selection.exclude);
  if (isCompactSelected(selection, normalized, predicateMatch)) {
    include.delete(normalized);
    exclude.add(normalized);
  } else {
    exclude.delete(normalized);
    include.add(normalized);
  }
  return { ...selection, include, exclude };
}

export function compactSelectedCount(selection: CompactSelection, total: number): number {
  return selection.mode === "all"
    ? Math.max(0, total - selection.exclude.size + selection.include.size)
    : Math.max(0, selection.include.size - selection.exclude.size);
}

export function serializeCompactSelection(selection: CompactSelection): CompactSelectionPayload {
  return {
    mode: selection.mode,
    predicate: selection.predicate,
    include: [...selection.include],
    exclude: [...selection.exclude],
  };
}
