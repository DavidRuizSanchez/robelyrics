import { NextResponse } from "next/server";
import { apiFetch, ApiError } from "@/lib/api";

// Proxy POST → /admin/instagram/queue/{id}/imagen/buscar. Body { indicaciones }.
// Devuelve la consulta usada y los candidatos de Google Imágenes; no cambia nada:
// la imagen la elige una persona y llega por la acción `imagen` con su URL.
export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  const numericId = Number(id);
  if (!Number.isFinite(numericId)) {
    return NextResponse.json({ error: "id no válido" }, { status: 400 });
  }
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    body = { indicaciones: "" };
  }
  try {
    const data = await apiFetch<unknown>(
      `/admin/instagram/queue/${numericId}/imagen/buscar`,
      { method: "POST", body },
    );
    return NextResponse.json(data);
  } catch (e) {
    if (e instanceof ApiError) {
      return NextResponse.json({ error: String(e.detail) }, { status: e.status });
    }
    return NextResponse.json({ error: "error interno" }, { status: 500 });
  }
}
