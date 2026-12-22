import { cookies } from "next/headers";

export const SESSION_COOKIE_NAME = "genie_session";

export function getBackendApiBaseUrl(): string {
  const configured =
    process.env.BACKEND_API_BASE_URL ||
    (process.env.NEXT_PUBLIC_API_BASE_URL?.startsWith("http")
      ? process.env.NEXT_PUBLIC_API_BASE_URL
      : undefined) ||
    "http://localhost:8000/api";
  return configured.replace(/\/+$/, "");
}

export function isSecureCookieRequest(req?: Request): boolean {
  if (process.env.COOKIE_SECURE === "true") return true;
  if (process.env.COOKIE_SECURE === "false") return false;
  if (req) {
    const proto = req.headers.get("x-forwarded-proto");
    if (proto) return proto.split(",")[0].trim() === "https";
    try {
      return new URL(req.url).protocol === "https:";
    } catch {
      return false;
    }
  }
  return process.env.NODE_ENV === "production";
}

export function buildCookieOptions(maxAgeSeconds?: number, req?: Request) {
  return {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: isSecureCookieRequest(req),
    path: "/",
    ...(typeof maxAgeSeconds === "number" ? { maxAge: maxAgeSeconds } : {}),
  };
}

export async function getSessionToken(): Promise<string | null> {
  const store = await cookies();
  return store.get(SESSION_COOKIE_NAME)?.value ?? null;
}
