/** Relationship counts arrive split by provenance (`{static, inferred}`); symbol counts are plain numbers. */
export function formatCount(value: unknown): string {
  if (typeof value === "number") return value.toLocaleString("en");
  if (value && typeof value === "object" && "static" in value && "inferred" in value) {
    const split = value as { static: number; inferred: number };
    return split.inferred > 0
      ? `${split.static.toLocaleString("en")} static · ${split.inferred.toLocaleString("en")} inferred`
      : split.static.toLocaleString("en");
  }
  return String(value);
}
