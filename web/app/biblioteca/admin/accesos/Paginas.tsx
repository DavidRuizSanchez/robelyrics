import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { Callout, Data, EmptyState, Metric, MetricGrid, Section, StatusBadge, Table, filterClass, tdClass } from "@/components/admin/ui";
import { cifra } from "@/lib/admin/labels";
import type { Params } from "./page";
import Grafica from "./Grafica";

type Fila = {
  path: string; pagina: string | null; googlebot: number; bing: number; ia_entrenamiento: number;
  ia_busqueda: number; ia_usuario: number; personas: number; ultimo_googlebot: string | null;
  googlebot_no_200: number; en_sitemap: boolean | null; status_monitor: number | null; noindex: boolean;
  clics: number; impresiones: number; posicion: number | null;
  profundidad: number | null; enlaces: number | null; enlaces_cuerpo: number | null; status_rastreo: number | null;
  ga4_sesiones: number; ga4_desde_ia: number; ga4_organico: number;
};
type Rastreo = {
  fecha: string | null; paginas_200?: number; huerfanas?: number; solo_menu?: number; profundas?: number;
  fuera_sitemap?: number; profundidad_maxima?: number | null;
  enlaces_no_200?: { path: string; status: number; redirige_a: string | null; enlaces: number; ejemplo_origen: string | null }[];
  lista_huerfanas?: { path: string; status: number }[];
  lista_fuera_sitemap?: { path: string; enlaces: number; ejemplo_origen: string | null }[];
};
type Datos = {
  desde: string; hasta: string; filas: Fila[]; sitemap_sin_googlebot: number; sitemap_con_googlebot: number;
  sitemap_total: number; googlebot_no_200: number; googlebot_fuera_sitemap: number; paginas_desde_asistentes: number;
  rastreadas_sin_impresiones: number; impresiones_sin_rastreo: number; gsc_hasta: string | null;
  googlebot_no_200_enlazadas: number | null; rastreo: Rastreo;
  gsc_clics_comparables: number; ga4_google_organico: number; ga4_hasta: string | null;
};

const ORDENES = [
  { value: "googlebot", label: "Googlebot" },
  { value: "impresiones", label: "Impresiones (GSC)" },
  { value: "clics", label: "Clics (GSC)" },
  { value: "ga4", label: "Sesiones (GA4)" },
  { value: "ia_usuario", label: "Visitas desde asistentes" },
  { value: "ia_busqueda", label: "IA que busca" },
  { value: "ia_entrenamiento", label: "IA que entrena" },
  { value: "bing", label: "Bing" },
  { value: "personas", label: "Personas" },
  { value: "pocos_enlaces", label: "Menos enlazadas (rastreo)" },
  { value: "profundidad", label: "Más profundas (rastreo)" },
];

function fechaHora(iso: string): string {
  return new Date(iso).toLocaleString("es-ES", { timeZone: "Europe/Madrid", dateStyle: "medium", timeStyle: "short" });
}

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
        <Metric label="Clics de Google que ve GA4"
                value={d.gsc_clics_comparables ? `${cifra((d.ga4_google_organico / d.gsc_clics_comparables) * 100)} %` : "—"}
                hint={`${cifra(d.ga4_google_organico)} sesiones orgánicas de Google en GA4 frente a ${cifra(d.gsc_clics_comparables)} clics en GSC. La diferencia: quien no acepta las cookies o bloquea GA4`} />
      </MetricGrid>
      <p className="text-xs text-ink-faint">
        Search Console va unos días por detrás (datos cerrados hasta {d.gsc_hasta ?? "—"}) y cuenta por día del Pacífico;
        GA4 (hasta {d.ga4_hasta ?? "—"}) por día de Madrid y solo a quien acepta las cookies; los logs, por día UTC. Para
        comparar, mejor periodos de una semana o más. Las sesiones de GA4 son la suma de cada día, que sale algo por encima
        del total del periodo que da GA4 (medido: 213 frente a 210 del 16 al 29-11), porque una sesión puede contar en dos
        días.
      </p>

      <Grafica titulo="Peticiones de páginas" sp={sp} alto={180}
               filtros={{ desde: sp.desde, hasta: sp.hasta, recurso: "pagina" }}
               help="Solo páginas (sin imágenes, JS ni navegación interna). Pulsa una serie para ver esas peticiones en el explorador." />

      {d.googlebot_no_200 > 0 && d.googlebot_no_200_enlazadas === null && (
        <Callout tone="warn" title="A Googlebot se le sirven redirecciones o errores">
          {cifra(d.googlebot_no_200)} páginas, marcadas en la tabla (columna Googlebot, «no 200»). Sin rastreo propio no se
          sabe si las enlaza la web o son URLs viejas que Google recuerda.
        </Callout>
      )}
      {d.googlebot_no_200 > 0 && d.googlebot_no_200_enlazadas !== null && (
        d.googlebot_no_200_enlazadas > 0 ? (
          <Callout tone="warn" title="La web enlaza a páginas que redirigen o fallan">
            De las {cifra(d.googlebot_no_200)} rutas que dan redirección o error a Googlebot, {cifra(d.googlebot_no_200_enlazadas)} siguen
            enlazadas desde la propia web. Cada una le cuesta un rastreo de más: hay que cambiar el enlace por la URL final
            (lista abajo, en «Rastreo propio»).
          </Callout>
        ) : (
          <Callout tone="info" title="Redirecciones a Googlebot: URLs viejas, nada que arreglar">
            Las {cifra(d.googlebot_no_200)} rutas que dan redirección o error a Googlebot no las enlaza ninguna página de la web
            (según el último rastreo). Son direcciones antiguas que Google recuerda y vuelve a pedir de vez en cuando; la
            redirección le lleva a la buena y dejará de pedirlas solo.
          </Callout>
        )
      )}

      <Section title="Rastreo propio" help="La web recorrida como un buscador, desde la portada y siguiendo enlaces. Se repite cada domingo.">
        {!d.rastreo.fecha ? (
          <EmptyState>Todavía no hay rastreo. Se lanza con scripts.accesos.rastrear.</EmptyState>
        ) : (
          <>
            <p className="mb-3 text-xs text-ink-faint">
              Último rastreo: {fechaHora(d.rastreo.fecha)}. {cifra(d.rastreo.paginas_200 ?? 0)} páginas responden bien; la más
              lejana está a {d.rastreo.profundidad_maxima ?? "—"} clics de la portada.
            </p>
            <MetricGrid>
              <Metric label="Enlaces a redirecciones o errores" value={cifra(d.rastreo.enlaces_no_200?.length ?? 0)}
                      tone={d.rastreo.enlaces_no_200?.length ? "warn" : "ok"} hint="destinos enlazados que no dan 200" />
              <Metric label="Huérfanas del sitemap" value={cifra(d.rastreo.huerfanas ?? 0)}
                      tone={d.rastreo.huerfanas ? "warn" : "ok"} hint="en el sitemap y sin ningún enlace que llegue" />
              <Metric label="A más de 3 clics" value={cifra(d.rastreo.profundas ?? 0)}
                      tone={d.rastreo.profundas ? "warn" : "ok"} hint="más lejos de la portada, menos rastreo" />
              <Metric label="Enlazadas y fuera del sitemap" value={cifra(d.rastreo.fuera_sitemap ?? 0)}
                      tone={d.rastreo.fuera_sitemap ? "warn" : "ok"} hint="páginas indexables que el sitemap no lista" />
              <Metric label="Solo en menú o pie" value={cifra(d.rastreo.solo_menu ?? 0)}
                      hint="del sitemap, sin enlace desde el cuerpo de ninguna página" />
            </MetricGrid>
            {!!d.rastreo.enlaces_no_200?.length && (
              <div className="mt-4">
                <Table head={["Destino enlazado", "Responde", "Lleva a", "Enlaces", "Por ejemplo, desde"]}>
                  {d.rastreo.enlaces_no_200.map((e) => (
                    <tr key={e.path}>
                      <td className={tdClass}><Data className="break-all">{e.path}</Data></td>
                      <td className={tdClass}><StatusBadge tone="warn">{e.status || "sin respuesta"}</StatusBadge></td>
                      <td className={tdClass}>{e.redirige_a ? <Data className="break-all">{e.redirige_a}</Data> : "—"}</td>
                      <td className={`${tdClass} font-mono text-right`}>{cifra(e.enlaces)}</td>
                      <td className={tdClass}>{e.ejemplo_origen ? <Data className="break-all">{e.ejemplo_origen}</Data> : "—"}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            )}
            {!!d.rastreo.lista_huerfanas?.length && (
              <p className="mt-3 text-sm text-ink-dim">
                Huérfanas: {d.rastreo.lista_huerfanas.map((h) => h.path).join(" · ")}
              </p>
            )}
            {!!d.rastreo.lista_fuera_sitemap?.length && (
              <p className="mt-3 text-sm text-ink-dim">
                Fuera del sitemap: {d.rastreo.lista_fuera_sitemap.map((h) => h.path).join(" · ")}
              </p>
            )}
          </>
        )}
      </Section>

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
        <Table head={["Página", "Googlebot", "Última", "Impr. · clics (GSC)", "Posición", "Sesiones (GA4)", "Enlaces · cuerpo", "Clics desde portada", "Bing", "IA entrena", "IA busca", "Desde asistentes", "Personas", "Monitor"]}>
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
              <td className={`${tdClass} font-mono text-right whitespace-nowrap`}>
                {cifra(f.ga4_sesiones)}
                {f.ga4_sesiones > 0 && <div className="text-xs text-ink-faint">{cifra(f.ga4_organico)} orgánicas{f.ga4_desde_ia ? ` · ${cifra(f.ga4_desde_ia)} IA` : ""}</div>}
              </td>
              <td className={`${tdClass} font-mono text-right whitespace-nowrap`}>
                {f.enlaces === null ? "—" : <>{cifra(f.enlaces)}<div className="text-xs text-ink-faint">{cifra(f.enlaces_cuerpo ?? 0)} cuerpo</div></>}
              </td>
              <td className={`${tdClass} font-mono text-right`}>{f.profundidad ?? "—"}</td>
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
