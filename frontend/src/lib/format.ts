export function formatDate(value: string | null | undefined): string {
  if (!value) return "never";
  return new Date(value).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}
