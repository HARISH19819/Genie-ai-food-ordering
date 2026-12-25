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
    res = await fetch(`${backendUrl}/eval/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { code: "backend_unavailable", message: "Unable to reach the Genie evaluation service." },
      { status: 503 },
    );
  }

  const data = await res.json().catch(() => null);
  if (!res.ok) {
    return NextResponse.json(
      data ?? { code: "eval_token_failed", message: "Unable to create evaluation session." },
      { status: res.status },
    );
  }

  const token = data?.token as string | undefined;
  if (!token) {
    return NextResponse.json(
      { code: "invalid_eval_response", message: "Backend did not return an evaluation token." },
      { status: 502 },
    );
  }

  const meRes = await fetch(`${backendUrl}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  }).catch(() => null);
  const user = meRes && meRes.ok ? await meRes.json() : null;

  const response = NextResponse.json({ user }, { status: 200 });
  response.cookies.set(SESSION_COOKIE_NAME, token, buildCookieOptions(3600, req));
  return response;
}
