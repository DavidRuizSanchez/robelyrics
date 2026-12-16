import { NextResponse } from "next/server";
import { apiFetch, ApiError } from "@/lib/api";

// GET → /admin/instagram/queue/{id}/rehacer : si sigue rehaciéndose el material.
// Lo pregunta el panel cada pocos segundos; es ligero a propósito.
export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const { id } = await params;
  const numericId = Number(id);
  if (!Number.isFinite(numericId)) {
    return NextResponse.json({ error: "id no válido" }, { status: 400 });
  }
  try {
    const data = await apiFetch<unknown>(`/admin/instagram/queue/${numericId}/rehacer`);
    return NextResponse.json(data);
  } catch (e) {
    if (e instanceof ApiError) {
      return NextResponse.json({ error: String(e.detail) }, { status: e.status });
    }
    return NextResponse.json({ error: "error interno" }, { status: 500 });
  }
}
