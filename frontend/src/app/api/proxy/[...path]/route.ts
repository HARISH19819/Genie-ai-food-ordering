import { NextRequest, NextResponse } from "next/server";
import {
  SESSION_COOKIE_NAME,
  buildCookieOptions,
  getBackendApiBaseUrl,
  getSessionToken,
} from "@/lib/auth/session";

const ALLOWED_ROOT_SEGMENTS = new Set(["profile", "restaurants", "cart", "orders", "groups", "chat"]);

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  if (!path.length || !ALLOWED_ROOT_SEGMENTS.has(path[0])) {
    return NextResponse.json(
      { code: "forbidden_proxy_path", message: "Requested API path is not allowed." },
      { status: 403 },
    );
  }

  // Prevent path traversal segments
  if (path.some((seg) => seg === ".." || seg === "." || seg.includes("\\"))) {
    return NextResponse.json(
      { code: "invalid_proxy_path", message: "Invalid path segment." },
      { status: 400 },
    );
  }

  const token = await getSessionToken();
  if (!token) {
    return NextResponse.json(
      { code: "missing_token", message: "Authentication required." },
      { status: 401 },
    );
  }

  const joined = path.map((seg) => encodeURIComponent(seg)).join("/");
  const search = req.nextUrl.search || "";
  const targetUrl = `${getBackendApiBaseUrl()}/${joined}${search}`;

  const hasBody = !["GET", "HEAD", "DELETE"].includes(req.method);
  const rawBody = hasBody ? await req.text() : undefined;

  try {
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(rawBody ? { "Content-Type": "application/json" } : {}),
      },
      body: rawBody || undefined,
      cache: "no-store",
    });

    if (upstream.status === 204) {
      return new NextResponse(null, { status: 204 });
    }

    const contentType = upstream.headers.get("content-type") || "application/json";
    const text = await upstream.text();
    const res = new NextResponse(text, {
      status: upstream.status,
      headers: { "Content-Type": contentType },
    });

    if (upstream.status === 401) {
      res.cookies.set(SESSION_COOKIE_NAME, "", buildCookieOptions(0, req));
    }
    return res;
  } catch {
    return NextResponse.json(
      { code: "backend_unavailable", message: "Unable to reach the Genie backend service." },
      { status: 503 },
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PATCH = proxyRequest;
export const DELETE = proxyRequest;
