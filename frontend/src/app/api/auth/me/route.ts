import { NextRequest, NextResponse } from "next/server";
import {
  SESSION_COOKIE_NAME,
  buildCookieOptions,
  getBackendApiBaseUrl,
  getSessionToken,
} from "@/lib/auth/session";

export const maxDuration = 60;

export async function GET(req: NextRequest) {
  const token = await getSessionToken();
  if (!token) {
    return NextResponse.json(
      { code: "missing_token", message: "Not authenticated." },
      { status: 401 },
    );
  }

  let res: Response;
  try {
    res = await fetch(`${getBackendApiBaseUrl()}/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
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
    const resp = NextResponse.json(
      data ?? { code: "unauthorized", message: "Session expired." },
      { status: res.status },
    );
    if (res.status === 401) {
      resp.cookies.set(SESSION_COOKIE_NAME, "", buildCookieOptions(0, req));
    }
    return resp;
  }

  return NextResponse.json(data, { status: 200 });
}
