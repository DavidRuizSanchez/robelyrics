import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { Callout, Data, EmptyState, Metric, MetricGrid, Section, StatusBadge, Table, tdClass } from "@/components/admin/ui";
import { BarrasApiladas, BarrasHorizontales, type Serie } from "@/components/admin/graficas";
import {
  ACCESO_ASISTENTE,
  ACCESO_CLASE,
  GRUPO_ACCESO,
  type GrupoAcceso,
  cifra,
  grupoDeClase,
} from "@/lib/admin/labels";
import type { Params } from "./page";

type Datos = {
  desde: string;
  hasta: string;
  por_dia: { dia: string; clase: string; hits: number }[];
  por_clase: { clase: string; hits: number; bytes: number }[];
  agentes: { clase: string; nombre: string; hits: number; verificados: number; no_coincide: number; firmados: number; paginas: number }[];
  ia_por_dia: { dia: string; clase: string; hits: number }[];
  desde_asistentes: { asistente: string; visitas: number }[];
  ga4_desde_asistentes: { asistente: string; sesiones: number }[];
  ga4_hasta: string | null;
  googlebot_por_dia: { dia: string; hits: number; verificados: number }[];
  agentes_nuevos: { clase: string; nombre: string; ua: string; first_seen: string; hits: number }[];
};

function diasEntre(desde: string, hasta: string): string[] {
  const out: string[] = [];
  const d = new Date(`${desde}T00:00:00Z`);
  const fin = new Date(`${hasta}T00:00:00Z`);
  while (d <= fin) {
    out.push(d.toISOString().slice(0, 10));
    d.setUTCDate(d.getUTCDate() + 1);
  }
  return out;
}

function explorar(filtros: Record<string, string>): string {
  return `/biblioteca/admin/accesos?${new URLSearchParams({ vista: "explorador", ...filtros })}`;
}

export default async function Resumen({ sp }: { sp: Params }) {
  const qs = new URLSearchParams();
  if (sp.desde) qs.set("desde", sp.desde);
  if (sp.hasta) qs.set("hasta", sp.hasta);
  let d: Datos | null = null;
  try {
    d = await apiFetch<Datos>(`/admin/accesos/resumen?${qs}`);
  } catch {
    d = null;
  }
  if (!d || !d.por_dia.length) {
    return <EmptyState>Aún no hay datos de acceso en este periodo. La ingesta corre cada hora.</EmptyState>;
  }

  const dias = diasEntre(d.desde, d.hasta);
  const idx = new Map(dias.map((x, i) => [x, i]));
  const grupos = Object.keys(GRUPO_ACCESO) as GrupoAcceso[];
  const series: Serie[] = grupos.map((g) => ({
    key: g, label: GRUPO_ACCESO[g].label, color: GRUPO_ACCESO[g].color, valores: dias.map(() => 0),
  }));
  for (const r of d.por_dia) {
    const g = grupoDeClase(r.clase);
    const i = idx.get(r.dia);
    if (!g || i === undefined) continue;
    series[grupos.indexOf(g)].valores[i] += r.hits;
  }
  const iaClases = ["ia_entrenamiento", "ia_busqueda", "ia_usuario", "agente"];
  const coloresIa = ["#3987e5", "#d95926", "#199e70", "#c98500"];
  const seriesIa: Serie[] = iaClases.map((c, k) => ({
    key: c, label: ACCESO_CLASE[c].label, color: coloresIa[k], valores: dias.map(() => 0),
  }));
  for (const r of d.ia_por_dia) {
    const i = idx.get(r.dia);
    const k = iaClases.indexOf(r.clase);
    if (i !== undefined && k >= 0) seriesIa[k].valores[i] += r.hits;
  }

  const total = (cl: string[]) => d!.por_clase.filter((c) => cl.includes(c.clase)).reduce((a, c) => a + c.hits, 0);
  const sinPropio = d.por_clase.filter((c) => c.clase !== "propio").reduce((a, c) => a + c.hits, 0);
  const personas = total(["persona_probable"]);
  const ia = total(iaClases);
  const gbot = d.googlebot_por_dia.reduce((a, x) => a + x.hits, 0);
  const gbotVer = d.googlebot_por_dia.reduce((a, x) => a + x.verificados, 0);
  const desdeIa = d.desde_asistentes.reduce((a, x) => a + x.visitas, 0);
  const noCoincide = d.agentes.reduce((a, x) => a + x.no_coincide, 0);

  return (
    <>
      <p className="text-sm text-ink-faint">
        Del {d.desde} al {d.hasta} (días UTC). Sin el tráfico propio (monitor, demonios de la Mac y este panel).
        Las tendencias salen de los resúmenes diarios, que se guardan para siempre.
      </p>
      <MetricGrid>
        <Metric label="Peticiones" value={cifra(sinPropio)} hint={`${cifra(personas)} de personas (${cifra((personas / Math.max(1, sinPropio)) * 100)} %)`} />
        <Metric label="Googlebot en páginas" value={cifra(gbot)} hint={`${cifra(gbotVer)} verificados por IP`}
                href={explorar({ agente: "Googlebot", recurso: "pagina" })} />
        <Metric label="IA y agentes" value={cifra(ia)} tone="ok" hint="entrenamiento, búsqueda, visitas de usuario y agentes"
                href={explorar({ clase: iaClases.join(",") })} />
        <Metric label="Personas desde un asistente" value={cifra(desdeIa)} tone={desdeIa ? "ok" : "neutral"}
                hint="páginas vistas con Referer, utm_source o app de un asistente" />
      </MetricGrid>

      {noCoincide > 0 && (
        <Callout tone="warn" title={`${cifra(noCoincide)} peticiones de bots con una IP que no es la suya`}>
          Dicen ser un bot que se puede verificar y su IP no está en nada de lo que publica su operador. Posible
          suplantación (no seguro: alguna lista está incompleta). El detalle, en <Link className="underline" href="/biblioteca/admin/accesos?vista=anomalias">Anomalías</Link>.
        </Callout>
      )}

      <Section title="Quién visita, día a día" help="Cada barra es un día. Pasa el ratón por un tramo para ver la cifra.">
        <BarrasApiladas dias={dias} series={series} titulo="Peticiones por día y por tipo de visitante" />
      </Section>

      <Section title="IA y agentes, día a día"
               help="Entrenamiento: recoge contenido para modelos. Búsqueda: indexa para responder. Visita de usuario: alguien preguntó a un asistente y este vino a leer. Las cifras de agentes son un suelo: uno que conduce un navegador normal no se distingue de una persona.">
        <BarrasApiladas dias={dias} series={seriesIa} alto={180} titulo="Peticiones de IA y agentes por día" />
      </Section>

      {(d.desde_asistentes.length > 0 || d.ga4_desde_asistentes.length > 0) && (
        <Section title="Personas que llegan desde un asistente"
          help="Páginas de entrada con Referer, utm_source o la app de un asistente, según los logs. GA4 cuenta sesiones y solo de quien acepta las cookies: siempre sale menos, y la diferencia es la proporción de quien no las acepta.">
          <BarrasHorizontales color={GRUPO_ACCESO.personas.color}
            filas={d.desde_asistentes.map((a) => ({
              key: a.asistente,
              label: <Link className="hover:underline" href={explorar({ asistente: a.asistente })}>{ACCESO_ASISTENTE[a.asistente] ?? a.asistente}</Link>,
              valor: a.visitas,
            }))} />
          <p className="mt-2 text-sm text-ink-dim">
            Según GA4{d.ga4_hasta ? ` (datos hasta ${d.ga4_hasta})` : ""}:{" "}
            {d.ga4_desde_asistentes.length
              ? d.ga4_desde_asistentes.map((a) => `${ACCESO_ASISTENTE[a.asistente] ?? a.asistente} ${cifra(a.sesiones)}`).join(" · ")
              : "ninguna sesión en el periodo"}.
          </p>
        </Section>
      )}

      <Section title="Bots" count={d.agentes.length} help="Ordenados por peticiones. «Verificados»: su IP está en los rangos que publica el operador o su DNS inverso lo confirma.">
        <Table head={["Bot", "Tipo", "Peticiones", "Páginas", "Verificación"]}>
          {d.agentes.map((a) => (
            <tr key={`${a.clase}-${a.nombre}`}>
              <td className={tdClass}>
                <Link className="hover:underline" href={explorar({ agente: a.nombre })}><Data>{a.nombre}</Data></Link>
              </td>
              <td className={tdClass}>
                <StatusBadge tone={ACCESO_CLASE[a.clase]?.tone ?? "neutral"}>{ACCESO_CLASE[a.clase]?.label ?? a.clase}</StatusBadge>
              </td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(a.hits)}</td>
              <td className={`${tdClass} font-mono text-right`}>{cifra(a.paginas)}</td>
              <td className={`${tdClass} text-xs text-ink-dim`}>
                {a.verificados ? `${cifra(a.verificados)} verificadas` : a.firmados ? `${cifra(a.firmados)} firmadas` : "sin forma de verificar"}
                {a.no_coincide > 0 && <span className="ml-2 text-warn">{cifra(a.no_coincide)} con IP ajena</span>}
              </td>
            </tr>
          ))}
        </Table>
      </Section>

      <Section title="Agentes nuevos esta semana" count={d.agentes_nuevos.length}
               help="User-agents de bots vistos por primera vez en los últimos 7 días.">
        {d.agentes_nuevos.length ? (
          <ul className="space-y-2">
            {d.agentes_nuevos.map((a) => (
              <li key={a.ua} className="text-sm">
                <StatusBadge tone={ACCESO_CLASE[a.clase]?.tone ?? "neutral"}>{ACCESO_CLASE[a.clase]?.label ?? a.clase}</StatusBadge>{" "}
                <Data>{a.nombre}</Data> <span className="text-ink-faint">· {cifra(a.hits)} peticiones</span>
                <div className="font-mono text-xs text-ink-faint break-all">{a.ua}</div>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState>Ninguno nuevo en la última semana.</EmptyState>
        )}
      </Section>
    </>
  );
}
