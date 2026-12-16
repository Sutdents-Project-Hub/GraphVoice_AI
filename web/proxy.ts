import { createHmac, timingSafeEqual } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

// Services sends /api/* directly to FastAPI. The Next server independently
// verifies the same ticket for HTML, RSC and prefetch requests.
const cookieName = "__Host-graphvoice";
const ns = BigInt(1_000_000_000);

function authenticatedPage(value: string): NextResponse | undefined {
  const key = process.env.GRAPHVOICE_SIGNING_KEY;
  if (!key || Buffer.byteLength(key.trim()) < 32 || !process.env.GRAPHVOICE_PASSWORD?.trim()) return;
  const match = /^([0-9]{19})[.]([a-f0-9]{32})[.]([a-f0-9]{64})$/.exec(value);
  if (!match) return;
  const [, deadline, nonce, mac] = match;
  const now = BigInt(Date.now()) * BigInt(1_000_000);
  const remaining = BigInt(deadline) - now;
  const sign = (payload: string) => createHmac("sha256", key).update(`login:${payload}`).digest();
  if (remaining <= BigInt(0) || !timingSafeEqual(sign(`${deadline}.${nonce}`), Buffer.from(mac, "hex"))) return;

  const response = NextResponse.next();
  const ttl = process.env.GRAPHVOICE_LOGIN_TTL_SECONDS ?? "";
  const maxAge = /^[1-9][0-9]{0,8}$/.test(ttl) ? Number(ttl) : 43200;
  if (remaining * BigInt(2) < BigInt(maxAge) * ns) {
    const payload = `${now + BigInt(maxAge) * ns}.${nonce}`;
    response.cookies.set(cookieName, `${payload}.${sign(payload).toString("hex")}`, {
      httpOnly: true, secure: true, sameSite: "strict", path: "/", maxAge,
    });
  }
  return response;
}

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (pathname === "/unlock" || pathname === "/api/unlock") return NextResponse.next();
  if (!process.env.VERCEL && process.env.GRAPHVOICE_LOCAL_DEV === "1" &&
      /^(?:localhost|127\.0\.0\.1)(?::\d+)?$/.test(request.headers.get("host") ?? "")) return NextResponse.next();

  const unlocked = authenticatedPage(request.cookies.get(cookieName)?.value ?? "");
  const response = unlocked ?? (pathname === "/api" || pathname.startsWith("/api/")
      ? new NextResponse(null, { status: 401 })
      : NextResponse.redirect(new URL("/unlock", request.url)));
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}

export const config = {
  matcher: ["/((?!_next/static/|favicon\\.ico$|icon\\.svg$).*)"],
};
