export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Chennai",
  "Delhi",
  "Hyderabad",
  "Mumbai",
  "Pune",
] as const;

export const SUPPORTED_CUISINES = [
  "Biryani",
  "Chinese",
  "Desserts",
  "Healthy",
  "North Indian",
  "Seafood",
  "South Indian",
  "Street Food",
] as const;

export const KNOWN_ALLERGENS = [
  "dairy",
  "egg",
  "gluten",
  "peanut",
  "shellfish",
  "soy",
  "tree_nut",
] as const;

export const DIET_OPTIONS = [
  { value: "veg", label: "Vegetarian", hint: "Plant-based & dairy dishes only" },
  { value: "jain", label: "Jain", hint: "Strict veg & jain-friendly dishes" },
  { value: "eggetarian", label: "Eggetarian", hint: "Vegetarian & egg dishes" },
  { value: "nonveg", label: "Non-Veg", hint: "All veg, egg & meat dishes" },
] as const;

export function formatINR(value: string | number | null | undefined): string {
  const numeric = typeof value === "string" ? Number(value) : value ?? 0;
  if (!Number.isFinite(numeric)) return "₹0.00";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: numeric % 1 === 0 ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(numeric);
}

export function formatPriceBand(band: number): string {
  const clamped = Math.min(4, Math.max(1, Math.round(band)));
  return "₹".repeat(clamped);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function formatAllergenLabel(allergen: string): string {
  return allergen.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatSpiceLabel(level: number): string {
  if (level <= 0) return "No spice";
  if (level === 1) return "Very mild";
  if (level === 2) return "Mild";
  if (level === 3) return "Medium";
  if (level === 4) return "Spicy";
  return "Extra spicy";
}
