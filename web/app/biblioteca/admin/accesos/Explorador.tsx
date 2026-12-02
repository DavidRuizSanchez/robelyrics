import Link from "next/link";
import { apiFetch } from "@/lib/api";
import {
  Callout,
  Data,
  EmptyState,
  Field,
  Section,
  StatusBadge,
  Table,
  buttonClass,
  filterClass,
  inputClass,
  tdClass,
} from "@/components/admin/ui";
import {
  ACCESO_ASISTENTE,
  ACCESO_CLASE,
  ACCESO_RECURSO,
  ACCESO_VERIFICACION,
  cifra,
} from "@/lib/admin/labels";
import type { Params } from "./page";
import Grafica from "./Grafica";

type Fila = {
  id: number; ts: string; method: string; path: string; query: string; status: number; bytes: number;
  duration_ms: number; ip: string | null; country: string | null; via_cloudflare: boolean;
  referer_host: string | null; asistente: string | null; recurso: string; pagina: string | null;
  clase: string; agente: string; verificacion: string | null; firma: string | null;
  next_cache: string | null; ua: string | null;
};
type Datos = {
  total: number; offset: number; limit: number; filas: Fila[]; detalle_desde: string | null;
  facetas: Record<string, { valor: string | null; n: number }[]>;
};

// Los filtros que entiende `/admin/accesos/peticiones` (mismos nombres en la URL).
const FILTROS = ["desde", "hasta", "clase", "agente", "verificacion", "status", "recurso", "pagina", "pais",
  "ip", "path", "referer", "asistente", "bytes_min", "bytes_max", "hora_desde", "hora_hasta", "propio", "ua"] as const;
const POR_PAGINA = 100;
const PAGINAS = ["portada", "artist", "album", "song", "person", "band", "theme", "place", "concept", "book",
  "post", "estudio", "discografia", "hub", "legal", "cuenta", "otra"];

function hora(iso: string): string {
  return new Date(iso).toLocaleString("es-ES", { timeZone: "Europe/Madrid", dateStyle: "short", timeStyle: "medium" });
}

function tamano(b: number): string {
  return b >= 1024 * 1024 ? `${cifra(b / 1024 / 1024, 1)} MB` : b >= 1024 ? `${cifra(b / 1024, 1)} KB` : `${b} B`;
}

export default async function Explorador({ sp }: { sp: Params }) {
  const activos: Record<string, string> = {};
  for (const k of FILTROS) if (sp[k]) activos[k] = sp[k]!;
  const offset = Math.max(0, Number(sp.offset) || 0);
  const qs = new URLSearchParams({ ...activos, offset: String(offset), limit: String(POR_PAGINA) });
  let d: Datos | null = null;
  try {
    d = await apiFetch<Datos>(`/admin/accesos/peticiones?${qs}`);
  } catch {
    d = null;
  }
  const url = (cambios: Record<string, string | undefined>) => {
    const p = new URLSearchParams({ vista: "explorador", ...activos });
    // La vista de la gráfica se conserva al filtrar desde la tabla o las facetas.
    if (sp.por) p.set("por", sp.por);
    if (sp.grano) p.set("grano", sp.grano);
    for (const [k, v] of Object.entries(cambios)) {
      if (v === undefined) p.delete(k);
      else p.set(k, v);
    }
    return `/biblioteca/admin/accesos?${p}`;
  };
  const csv = `/biblioteca/admin/accesos/api/csv?${new URLSearchParams(activos)}`;
  const nFiltros = Object.keys(activos).length;

  return (
    <>
      <Section title="Filtros" help="Las horas son de Madrid. «IP» busca por prefijo (66.249 encuentra 66.249.66.1). «Ruta» y «Referer» buscan por contenido. Estado: un código (404) o una familia (4xx).">
        <form method="get" action="/biblioteca/admin/accesos" className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <input type="hidden" name="vista" value="explorador" />
          {sp.por && <input type="hidden" name="por" value={sp.por} />}
          {sp.grano && <input type="hidden" name="grano" value={sp.grano} />}
          <Field label="Desde" htmlFor="f-desde"><input id="f-desde" type="date" name="desde" defaultValue={sp.desde} className={inputClass} /></Field>
          <Field label="Hasta" htmlFor="f-hasta"><input id="f-hasta" type="date" name="hasta" defaultValue={sp.hasta} className={inputClass} /></Field>
          <Field label="Tipo de visitante" htmlFor="f-clase">
            <select id="f-clase" name="clase" defaultValue={sp.clase ?? ""} className={inputClass}>
              <option value="">Todos (sin lo propio)</option>
              <option value="ia_entrenamiento,ia_busqueda,ia_usuario,agente">IA y agentes</option>
              {Object.entries(ACCESO_CLASE).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
          </Field>
          <Field label="Bot (nombre exacto)" htmlFor="f-agente"><input id="f-agente" name="agente" defaultValue={sp.agente} placeholder="Googlebot" className={inputClass} /></Field>
          <Field label="Verificación" htmlFor="f-ver">
            <select id="f-ver" name="verificacion" defaultValue={sp.verificacion ?? ""} className={inputClass}>
              <option value="">Cualquiera</option>
              {Object.entries(ACCESO_VERIFICACION).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
          </Field>
          <Field label="Estado HTTP" htmlFor="f-status"><input id="f-status" name="status" defaultValue={sp.status} placeholder="404 o 4xx" className={inputClass} /></Field>
          <Field label="Recurso" htmlFor="f-rec">
            <select id="f-rec" name="recurso" defaultValue={sp.recurso ?? ""} className={inputClass}>
              <option value="">Cualquiera</option>
              {Object.entries(ACCESO_RECURSO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Tipo de página" htmlFor="f-pag">
            <select id="f-pag" name="pagina" defaultValue={sp.pagina ?? ""} className={inputClass}>
              <option value="">Cualquiera</option>
              {PAGINAS.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </Field>
          <Field label="Ruta contiene (=/ruta, exacta)" htmlFor="f-path"><input id="f-path" name="path" defaultValue={sp.path} placeholder="/robe/" className={inputClass} /></Field>
          <Field label="User-agent (exacto)" htmlFor="f-ua"><input id="f-ua" name="ua" defaultValue={sp.ua} className={inputClass} /></Field>
          <Field label="IP (prefijo)" htmlFor="f-ip"><input id="f-ip" name="ip" defaultValue={sp.ip} className={inputClass} /></Field>
          <Field label="País (2 letras)" htmlFor="f-pais"><input id="f-pais" name="pais" defaultValue={sp.pais} maxLength={2} className={inputClass} /></Field>
          <Field label="Referer contiene" htmlFor="f-ref"><input id="f-ref" name="referer" defaultValue={sp.referer} placeholder="google" className={inputClass} /></Field>
          <Field label="Llega desde asistente" htmlFor="f-asis">
            <select id="f-asis" name="asistente" defaultValue={sp.asistente ?? ""} className={inputClass}>
              <option value="">Da igual</option>
              {Object.entries(ACCESO_ASISTENTE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Tamaño (bytes)" htmlFor="f-bmin">
            <div className="flex gap-2">
              <input id="f-bmin" name="bytes_min" type="number" min={0} defaultValue={sp.bytes_min} placeholder="mín." className={inputClass} />
              <input name="bytes_max" type="number" min={0} defaultValue={sp.bytes_max} placeholder="máx." className={inputClass} aria-label="Tamaño máximo" />
            </div>
          </Field>
          <Field label="Hora (Madrid)" htmlFor="f-h0">
            <div className="flex gap-2">
              <input id="f-h0" name="hora_desde" type="number" min={0} max={23} defaultValue={sp.hora_desde} placeholder="0" className={inputClass} />
              <input name="hora_hasta" type="number" min={0} max={23} defaultValue={sp.hora_hasta} placeholder="23" className={inputClass} aria-label="Hora hasta" />
            </div>
          </Field>
          <label className="flex items-center gap-2 text-sm text-ink-dim self-end pb-2">
            <input type="checkbox" name="propio" value="true" defaultChecked={sp.propio === "true"} /> Incluir tráfico propio
          </label>
          <div className="col-span-2 md:col-span-4 flex flex-wrap gap-2">
            <button type="submit" className={buttonClass("primary")}>Filtrar</button>
            {nFiltros > 0 && <Link href="/biblioteca/admin/accesos?vista=explorador" className={buttonClass("ghost")}>Quitar filtros</Link>}
            <a href={csv} className={buttonClass("secondary")}>Descargar CSV (hasta 50.000)</a>
          </div>
        </form>
      </Section>

      <Grafica titulo="Peticiones en el tiempo" sp={sp} filtros={activos} alFiltrar="aqui"
               help="Con los filtros de arriba. Cambia la vista para cortar por bot, user-agent, código, ruta…" />

      {!d ? (
        <EmptyState>No se pudieron cargar las peticiones.</EmptyState>
      ) : (
        <>
          <Callout tone="info" title="Detalle de los últimos 30 días">
            Cada petición con su IP se guarda 30 días (política de privacidad). Hay detalle desde{" "}
            {d.detalle_desde ? hora(d.detalle_desde) : "—"}; para periodos más largos están las tendencias del resumen.
          </Callout>

          <Section title="Por dónde cortar" help="Pulsa un valor para filtrar por él.">
            <div className="space-y-2">
              {Object.entries(d.facetas).map(([k, valores]) => (
                <div key={k} className="flex flex-wrap items-center gap-1.5 text-sm">
                  <span className="w-24 text-ink-faint">{({ clase: "Visitante", recurso: "Recurso", status: "Estado", pais: "País", verificacion: "Verificación" } as Record<string, string>)[k] ?? k}</span>
                  {valores.map((v) => {
                    const valor = v.valor ?? "";
                    const filtro = k === "status" ? "status" : k;
                    const etiqueta = k === "clase" ? ACCESO_CLASE[valor]?.label ?? valor
                      : k === "recurso" ? ACCESO_RECURSO[valor] ?? valor
                      : k === "verificacion" ? (valor ? ACCESO_VERIFICACION[valor]?.label ?? valor : "Persona / no aplica")
                      : valor || "—";
                    const activo = activos[filtro] === valor;
                    return valor || k !== "verificacion" ? (
                      <Link key={valor} href={url({ [filtro]: activo ? undefined : valor, offset: undefined })} className={filterClass(activo)}>
                        {etiqueta} <span className="font-mono text-xs text-ink-faint">{cifra(v.n)}</span>
                      </Link>
                    ) : (
                      <span key="nulo" className="text-xs text-ink-faint">{etiqueta} {cifra(v.n)}</span>
                    );
                  })}
                </div>
              ))}
            </div>
          </Section>

          <Section title="Peticiones" count={cifra(d.total)}>
            {d.filas.length === 0 ? (
              <EmptyState>Nada con estos filtros.</EmptyState>
            ) : (
              <Table head={["Hora (Madrid)", "Ruta", "Estado", "Visitante", "IP · país", "Tamaño · tiempo"]}>
                {d.filas.map((f) => (
                  <tr key={f.id}>
                    <td className={`${tdClass} font-mono text-xs whitespace-nowrap`}>{hora(f.ts)}</td>
                    <td className={`${tdClass} max-w-[22rem]`}>
                      <Data className="break-all">{f.path}{f.query ? `?${f.query}` : ""}</Data>
                      <div className="text-xs text-ink-faint">
                        {ACCESO_RECURSO[f.recurso] ?? f.recurso}{f.pagina ? ` · ${f.pagina}` : ""}
                        {f.referer_host ? ` · desde ${f.referer_host}` : ""}
                        {f.asistente ? ` · asistente: ${ACCESO_ASISTENTE[f.asistente] ?? f.asistente}` : ""}
                      </div>
                    </td>
                    <td className={`${tdClass} font-mono`}>
                      <span className={f.status >= 500 ? "text-danger" : f.status >= 400 ? "text-warn" : f.status >= 300 ? "text-info" : "text-ink"}>{f.status}</span>
                    </td>
                    <td className={tdClass}>
                      <StatusBadge tone={ACCESO_CLASE[f.clase]?.tone ?? "neutral"} title={f.ua ?? undefined}>
                        {f.clase === "persona_probable" ? "Persona" : f.agente}
                      </StatusBadge>
                      {f.verificacion && (
                        <div className="mt-0.5 text-xs text-ink-faint" title={ACCESO_VERIFICACION[f.verificacion]?.hint}>
                          {ACCESO_VERIFICACION[f.verificacion]?.label ?? f.verificacion}
                          {f.firma ? ` · firma ${f.firma}` : ""}
                        </div>
                      )}
                      {f.ua && <div className="mt-0.5 max-w-[16rem] truncate font-mono text-[11px] text-ink-faint" title={f.ua}>{f.ua}</div>}
                    </td>
                    <td className={`${tdClass} font-mono text-xs`}>
                      <Link href={url({ ip: f.ip ?? undefined, offset: undefined })} className="hover:underline">{f.ip ?? "—"}</Link>
                      <div className="text-ink-faint">{f.country ?? "—"}{f.via_cloudflare ? "" : " · directa"}</div>
                    </td>
                    <td className={`${tdClass} font-mono text-xs text-right whitespace-nowrap`}>
                      {tamano(f.bytes)}<div className="text-ink-faint">{cifra(f.duration_ms)} ms</div>
                    </td>
                  </tr>
                ))}
              </Table>
            )}
            <div className="mt-3 flex flex-wrap items-center gap-2 text-sm text-ink-dim">
              {offset > 0 && <Link className={buttonClass("secondary", "sm")} href={url({ offset: String(Math.max(0, offset - POR_PAGINA)) })}>← Anteriores</Link>}
              <span>{cifra(d.total ? offset + 1 : 0)}–{cifra(Math.min(offset + POR_PAGINA, d.total))} de {cifra(d.total)}</span>
              {offset + POR_PAGINA < d.total && <Link className={buttonClass("secondary", "sm")} href={url({ offset: String(offset + POR_PAGINA) })}>Siguientes →</Link>}
            </div>
          </Section>
        </>
      )}
    </>
  );
}
