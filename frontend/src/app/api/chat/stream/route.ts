import { NextRequest, NextResponse } from "next/server";
import { getBackendApiBaseUrl, getSessionToken } from "@/lib/auth/session";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const token = await getSessionToken();
  if (!token) {
    return NextResponse.json(
      { code: "missing_token", message: "Authentication required." },
      { status: 401 },
    );
  }

  const rawBody = await req.text();
  try {
    const upstream = await fetch(`${getBackendApiBaseUrl()}/chat/stream`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: rawBody,
      cache: "no-store",
      signal: req.signal,
    });

    if (!upstream.ok || !upstream.body) {
      const errBody = await upstream.text().catch(() => "");
      return new NextResponse(
        errBody || JSON.stringify({ code: "stream_error", message: "Chat stream failed." }),
        {
          status: upstream.status || 503,
          headers: { "Content-Type": "application/json" },
        },
      );
    }

    return new NextResponse(upstream.body, {
      status: 200,
      headers: {
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache, no-transform",
        Connection: "keep-alive",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    return NextResponse.json(
      { code: "backend_unavailable", message: "Unable to connect to Genie streaming service." },
      { status: 503 },
    );
  }
}
