import { NextRequest, NextResponse } from "next/server";
import { SESSION_COOKIE_NAME, buildCookieOptions } from "@/lib/auth/session";

export async function POST(req: NextRequest) {
  const response = NextResponse.json({ ok: true }, { status: 200 });
  response.cookies.set(SESSION_COOKIE_NAME, "", buildCookieOptions(0, req));
  return response;
}
