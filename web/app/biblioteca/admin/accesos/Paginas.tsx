import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { Callout, Data, EmptyState, Metric, MetricGrid, Section, StatusBadge, Table, filterClass, tdClass } from "@/components/admin/ui";
import { cifra } from "@/lib/admin/labels";
import type { Params } from "./page";

type Fila = {
  path: string; pagina: string | null; googlebot: number; bing: number; ia_entrenamiento: number;
  ia_busqueda: number; ia_usuario: number; personas: number; ultimo_googlebot: string | null;
  googlebot_no_200: number; en_sitemap: boolean | null; status_monitor: number | null; noindex: boolean;
  clics: number; impresiones: number; posicion: number | null;
};
type Datos = {
  desde: string; hasta: string; filas: Fila[]; sitemap_sin_googlebot: number; sitemap_con_googlebot: number;
  sitemap_total: number; googlebot_no_200: number; googlebot_fuera_sitemap: number; paginas_desde_asistentes: number;
  rastreadas_sin_impresiones: number; impresiones_sin_rastreo: number; gsc_hasta: string | null;
};

const ORDENES = [
  { value: "googlebot", label: "Googlebot" },
  { value: "impresiones", label: "Impresiones (GSC)" },
  { value: "clics", label: "Clics (GSC)" },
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


  return (
    <>
      <p className="text-sm text-ink-faint">
        Del {d.desde} al {d.hasta}. Cada página con quién la ha pedido, cruzada con el monitor diario (si está en el
        sitemap, su estado y si lleva noindex) y con Search Console. Solo páginas, robots.txt, sitemaps y llms.txt.
      </p>
      <MetricGrid>
        <Metric label="Del sitemap sin visita de Googlebot" value={cifra(d.sitemap_sin_googlebot)}
                tone={d.sitemap_sin_googlebot ? "warn" : "ok"}
                hint={`de ${cifra(d.sitemap_total)} páginas del sitemap (${cifra(d.sitemap_con_googlebot)} visitadas)`} />
        <Metric label="Googlebot recibe redirección o error" value={cifra(d.googlebot_no_200)}
                tone={d.googlebot_no_200 ? "warn" : "ok"} hint="páginas con alguna respuesta distinta de 200" />
        <Metric label="Googlebot fuera del sitemap" value={cifra(d.googlebot_fuera_sitemap)}
                hint="rutas rastreadas que no están en el sitemap" />
        <Metric label="Páginas leídas desde asistentes" value={cifra(d.paginas_desde_asistentes)} tone="ok"
                hint="ChatGPT-User, Claude-User, agentes…" />
        <Metric label="Rastreadas sin impresiones" value={cifra(d.rastreadas_sin_impresiones)}
                hint="Googlebot las visita y no salen en Google (GSC)" />
        <Metric label="Con impresiones y sin rastreo" value={cifra(d.impresiones_sin_rastreo)}
                hint="salen en Google y Googlebot no ha vuelto en el periodo" />
      </MetricGrid>
      <p className="text-xs text-ink-faint">
        Search Console va unos días por detrás (datos cerrados hasta {d.gsc_hasta ?? "—"}) y cuenta por día del Pacífico;
        los logs, por día UTC. Para comparar, mejor periodos de una semana o más.
      </p>

      {d.googlebot_no_200 > 0 && (
        <Callout tone="warn" title="A Googlebot se le sirven redirecciones o errores">
          Cada redirección le cuesta un rastreo de más. Suele ser un enlace interno que apunta a la URL vieja.
          Las {cifra(d.googlebot_no_200)} páginas están marcadas en la tabla (columna Googlebot, «no 200»).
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
        <Table head={["Página", "Googlebot", "Última", "Impr. · clics (GSC)", "Posición", "Bing", "IA entrena", "IA busca", "Desde asistentes", "Personas", "Monitor"]}>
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
              <td className={`${tdClass} font-mono text-right whitespace-nowrap`}>
                {cifra(f.impresiones)}<div className="text-xs text-ink-faint">{cifra(f.clics)} clics</div>
              </td>
              <td className={`${tdClass} font-mono text-right`}>{f.posicion !== null ? cifra(f.posicion, 1) : "—"}</td>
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
        {d.sitemap_sin_googlebot > 0 && (
          <p className="mt-2 text-sm text-ink-faint">
            {cifra(d.sitemap_sin_googlebot)} páginas del sitemap no tienen ni una visita de Googlebot en el periodo. Ordena por
            Googlebot y ve al final de la tabla para verlas.
          </p>
        )}
      </Section>
    </>
  );
}
