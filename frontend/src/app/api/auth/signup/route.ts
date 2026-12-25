import { NextRequest, NextResponse } from "next/server";
import {
  SESSION_COOKIE_NAME,
  buildCookieOptions,
  getBackendApiBaseUrl,
} from "@/lib/auth/session";

export const maxDuration = 60;

export async function POST(req: NextRequest) {
  const payload = await req.json().catch(() => null);
  const backendUrl = getBackendApiBaseUrl();

  let res: Response;
  try {
    res = await fetch(`${backendUrl}/auth/signup`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { code: "backend_unavailable", message: "Unable to reach the Genie authentication service." },
      { status: 503 },
    );
  }

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    return NextResponse.json(
      data ?? { code: "signup_failed", message: "Unable to create account." },
      { status: res.status },
    );
  }

  const token = data?.access_token as string | undefined;
  const expiresIn = typeof data?.expires_in === "number" ? data.expires_in : 7200;
  if (!token) {
    return NextResponse.json(
      { code: "invalid_auth_response", message: "Authentication server returned no token." },
      { status: 502 },
    );
  }

  const meRes = await fetch(`${backendUrl}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  }).catch(() => null);
  const user = meRes && meRes.ok ? await meRes.json() : null;

  const response = NextResponse.json({ user }, { status: 201 });
  response.cookies.set(SESSION_COOKIE_NAME, token, buildCookieOptions(expiresIn, req));
  return response;
}
