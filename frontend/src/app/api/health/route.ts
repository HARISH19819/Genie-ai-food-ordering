import { NextResponse } from "next/server";
import { getBackendApiBaseUrl } from "@/lib/auth/session";

export const maxDuration = 60;

/**
 * Lightweight backend wake-up proxy.
 * Hits FastAPI's DB-free `/health` endpoint so Render Free spins up while
 * the user is still typing credentials on `/login` or `/signup`.
 */
export async function GET() {
  const rootUrl = getBackendApiBaseUrl().replace(/\/api$/, "");
  try {
    const res = await fetch(`${rootUrl}/health`, {
      cache: "no-store",
    });
    return NextResponse.json(
      { ok: res.ok },
      { status: res.ok ? 200 : 503 },
    );
  } catch {
    return NextResponse.json({ ok: false }, { status: 503 });
  }
}
