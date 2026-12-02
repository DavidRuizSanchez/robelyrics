import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { Callout, Data, EmptyState, Metric, MetricGrid, Section, StatusBadge, Table, filterClass, tdClass } from "@/components/admin/ui";
import { cifra } from "@/lib/admin/labels";
import type { Params } from "./page";

type Fila = {
  path: string; pagina: string | null; googlebot: number; bing: number; ia_entrenamiento: number;
  ia_busqueda: number; ia_usuario: number; personas: number; ultimo_googlebot: string | null;
  googlebot_no_200: number; en_sitemap: boolean | null; status_monitor: number | null; noindex: boolean;
};
type Datos = { desde: string; hasta: string; filas: Fila[]; sitemap_sin_googlebot: number };

const ORDENES = [
  { value: "googlebot", label: "Googlebot" },
  { value: "ia_usuario", label: "Visitas desde asistentes" },
  { value: "ia_busqueda", label: "IA que busca" },
  { value: "ia_entrenamiento", label: "IA que entrena" },
  { value: "bing", label: "Bing" },
  { value: "personas", label: "Personas" },
];

function hace(iso: string | null): string {
  if (!iso) return "—";
  const dias = Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000);
  return dias <= 0 ? "hoy" : dias === 1 ? "ayer" : `hace ${dias} días`;
}

export default async function Paginas({ sp }: { sp: Params }) {
  const orden = ORDENES.some((o) => o.value === sp.orden) ? sp.orden! : "googlebot";
  const qs = new URLSearchParams({ orden, limit: "600" });
  if (sp.desde) qs.set("desde", sp.desde);
  if (sp.hasta) qs.set("hasta", sp.hasta);
  let d: Datos | null = null;
  try {
    d = await apiFetch<Datos>(`/admin/accesos/paginas?${qs}`);
  } catch {
    d = null;
  }
  if (!d) return <EmptyState>No se pudieron cargar las páginas.</EmptyState>;

  const conProblema = d.filas.filter((f) => f.googlebot_no_200 > 0);
  const sinVisita = d.filas.filter((f) => f.en_sitemap && f.googlebot === 0);
  const fueraSitemap = d.filas.filter((f) => f.googlebot > 0 && f.en_sitemap === null && f.pagina && f.pagina !== "otra");

  return (
    <>
      <p className="text-sm text-ink-faint">
        Del {d.desde} al {d.hasta}. Cada página con quién la ha pedido, cruzada con el monitor diario (si está en el
        sitemap, su estado y si lleva noindex). Solo páginas, robots.txt, sitemaps y llms.txt.
      </p>
      <MetricGrid>
        <Metric label="Del sitemap sin visita de Googlebot" value={cifra(d.sitemap_sin_googlebot)}
                tone={d.sitemap_sin_googlebot ? "warn" : "ok"} hint="en el periodo elegido" />
        <Metric label="Googlebot recibe redirección o error" value={cifra(conProblema.length)}
                tone={conProblema.length ? "warn" : "ok"} hint="páginas con alguna respuesta distinta de 200" />
        <Metric label="Googlebot fuera del sitemap" value={cifra(fueraSitemap.length)}
                hint="páginas rastreadas que el monitor no tiene en el sitemap" />
        <Metric label="Páginas con visitas desde asistentes" value={cifra(d.filas.filter((f) => f.ia_usuario > 0).length)} tone="ok" />
      </MetricGrid>

      {conProblema.length > 0 && (
        <Callout tone="warn" title="A Googlebot se le sirven redirecciones o errores">
          Cada redirección le cuesta un rastreo de más. Suele ser un enlace interno que apunta a la URL vieja.
          Las {cifra(conProblema.length)} páginas están marcadas en la tabla.
        </Callout>
      )}

      <Section title="Ordenar por">
        <div className="flex flex-wrap gap-2">
          {ORDENES.map((o) => (
            <Link key={o.value} className={filterClass(orden === o.value)}
                  href={`/biblioteca/admin/accesos?${new URLSearchParams({ vista: "paginas", orden: o.value, ...(sp.desde ? { desde: sp.desde } : {}), ...(sp.hasta ? { hasta: sp.hasta } : {}) })}`}>
              {o.label}
            </Link>
          ))}
        </div>
      </Section>

      <Section title="Páginas" count={cifra(d.filas.length)}>
        <Table head={["Página", "Googlebot", "Última", "Bing", "IA entrena", "IA busca", "Desde asistentes", "Personas", "Monitor"]}>
          {d.filas.map((f) => (
            <tr key={f.path}>
              <td className={`${tdClass} max-w-[20rem]`}>
                <Link className="hover:underline" href={`/biblioteca/admin/accesos?${new URLSearchParams({ vista: "explorador", path: f.path })}`}>
                  <Data className="break-all">{f.path}</Data>
                </Link>
                {f.pagina && <div className="text-xs text-ink-faint">{f.pagina}</div>}
              </td>
              <td className={`${tdClass} font-mono text-right`}>
                {cifra(f.googlebot)}
                {f.googlebot_no_200 > 0 && <div className="text-xs text-warn">{cifra(f.googlebot_no_200)} no 200</div>}
              </td>
              <td className={`${tdClass} text-xs whitespace-nowrap text-ink-dim`}>{hace(f.ultimo_googlebot)}</td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(f.bing)}</td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(f.ia_entrenamiento)}</td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(f.ia_busqueda)}</td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(f.ia_usuario)}</td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(f.personas)}</td>
              <td className={`${tdClass} text-xs`}>
                {f.en_sitemap === null ? <span className="text-ink-faint">fuera del monitor</span> : (
                  <>
                    <StatusBadge tone={f.status_monitor === 200 ? "ok" : "warn"}>{f.status_monitor ?? "—"}</StatusBadge>
                    {f.en_sitemap ? " sitemap" : " fuera del sitemap"}
                    {f.noindex && <span className="ml-1 text-warn">noindex</span>}
                  </>
                )}
              </td>
            </tr>
          ))}
        </Table>
        {sinVisita.length > 0 && (
          <p className="mt-2 text-sm text-ink-faint">
            {cifra(sinVisita.length)} páginas del sitemap no tienen ni una visita de Googlebot en el periodo: aparecen con 0 en la tabla.
          </p>
        )}
      </Section>
    </>
  );
}
