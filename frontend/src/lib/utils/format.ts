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

/**
 * Compute a clear IST reopening countdown label for closed restaurants.
 */
export function getOpensAtLabel(
  openHours: string,
  isOpenFlag: boolean,
  now: Date = new Date(),
): string {
  if (!isOpenFlag) return "Closed (unavailable)";
  const match = /^(\d{2}):(\d{2})-(\d{2}):(\d{2})$/.exec(openHours.trim());
  if (!match) return `Hours: ${openHours}`;
  const openH = Number(match[1]);
  const openM = Number(match[2]);
  const openMinutes = openH * 60 + openM;

  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(now);
  const curH = Number(parts.find((p) => p.type === "hour")?.value ?? 0) % 24;
  const curM = Number(parts.find((p) => p.type === "minute")?.value ?? 0);
  const curMinutes = curH * 60 + curM;

  let diff = openMinutes - curMinutes;
  if (diff <= 0) diff += 24 * 60;
  const h = Math.floor(diff / 60);
  const m = diff % 60;
  const hh = String(openH).padStart(2, "0");
  const mm = String(openM).padStart(2, "0");
  const waitStr = h > 0 ? `${h}h ${m}m` : `${m}m`;
  return `Opens at ${hh}:${mm} IST (in ${waitStr})`;
}

/**
 * Extract a normalized group share code (e.g. ``GRP-5URMYN``) from a full
 * shared URL, pasted message, or bare code. Returns ``null`` if invalid.
 */
export function extractGroupCode(input: string): string | null {
  const trimmed = input.trim();
  if (!trimmed) return null;
  const codeMatch = /\b(GRP-[A-Z0-9]{4,12})\b/i.exec(trimmed);
  if (codeMatch) return codeMatch[1].toUpperCase();
  const urlMatch = /\/group\/([A-Za-z0-9-]+)(?:[/?#]|$)/i.exec(trimmed);
  if (urlMatch && /^GRP-[A-Z0-9]{4,12}$/i.test(urlMatch[1])) {
    return urlMatch[1].toUpperCase();
  }
  return null;
}
