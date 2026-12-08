import Link from "next/link";
import { redirect } from "next/navigation";
import { apiFetch } from "@/lib/api";
import type { AuthMe } from "@/lib/types";
import { AdminPage, filterClass } from "@/components/admin/ui";
import Resumen from "./Resumen";
import Explorador from "./Explorador";
import Paginas from "./Paginas";
import Anomalias from "./Anomalias";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Logs de acceso · Admin · Entre Interiores",
  robots: { index: false, follow: false },
};

const VISTAS = [
  { value: "resumen", label: "Resumen" },
  { value: "explorador", label: "Explorador" },
  { value: "paginas", label: "Páginas" },
  { value: "anomalias", label: "Anomalías" },
] as const;

export type Params = Record<string, string | undefined>;

export default async function AdminLogsPage({ searchParams }: { searchParams: Promise<Params> }) {
  let me: AuthMe;
  try {
    me = await apiFetch<AuthMe>("/auth/me");
  } catch {
    redirect("/login?from=/biblioteca/admin/accesos");
  }
  if (!me!.is_admin) redirect("/biblioteca");

  const sp = await searchParams;
  const vista = VISTAS.some((v) => v.value === sp.vista) ? sp.vista! : "resumen";

  return (
    <AdminPage
      title="Logs de acceso"
      intro="Quién visita la web según el log del servidor: personas, buscadores, IA que entrena, IA que busca, visitas lanzadas desde un asistente y agentes. Cada bot se verifica contra las IPs que publica su operador."
    >
      <nav className="flex flex-wrap gap-2" aria-label="Vistas">
        {VISTAS.map((v) => (
          <Link key={v.value} href={`/biblioteca/admin/accesos?vista=${v.value}`} className={filterClass(vista === v.value)}
                aria-current={vista === v.value ? "page" : undefined}>
            {v.label}
          </Link>
        ))}
      </nav>
      {vista === "resumen" && <Resumen sp={sp} />}
      {vista === "explorador" && <Explorador sp={sp} />}
      {vista === "paginas" && <Paginas sp={sp} />}
      {vista === "anomalias" && <Anomalias sp={sp} />}
    </AdminPage>
  );
}
