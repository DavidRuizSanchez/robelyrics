// Descarga en CSV del explorador de logs: reenvía los filtros al api con la sesión
// del admin (la cookie HttpOnly no viaja al api desde el navegador).
import { cookies } from "next/headers";
import { NextResponse, type NextRequest } from "next/server";
import { TOKEN_COOKIE } from "@/lib/api";

const API_BASE = process.env.API_INTERNAL_URL || "http://api:8000";

export async function GET(req: NextRequest) {
  const token = (await cookies()).get(TOKEN_COOKIE)?.value;
  if (!token) return NextResponse.json({ error: "sin sesión" }, { status: 401 });
  const res = await fetch(`${API_BASE}/admin/accesos/peticiones.csv?${req.nextUrl.searchParams}`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok) return NextResponse.json({ error: `api ${res.status}` }, { status: res.status });
  return new NextResponse(await res.text(), {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": 'attachment; filename="peticiones.csv"',
    },
  });
}
