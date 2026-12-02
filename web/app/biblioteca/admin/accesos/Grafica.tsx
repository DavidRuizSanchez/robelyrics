// Gráfica de peticiones por día u hora, cortada por la dimensión que se elija y con los
// mismos filtros que el explorador (02-12-2026). Server component: cada clic es un
// enlace (filtrar por una serie, bajar a un día por horas, cambiar de vista), así que
// la gráfica sigue a los filtros sin estado en el cliente y la URL se puede compartir.

import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { EmptyState, Section, filterClass } from "@/components/admin/ui";
import { BarrasApiladas, COLOR_OTROS, coloresEnOrden, type Serie } from "@/components/admin/graficas";
import {
  ACCESO_ASISTENTE,
  ACCESO_CLASE,
  ACCESO_RECURSO,
  ACCESO_VERIFICACION,
  GRUPO_ACCESO,
  cifra,
  type GrupoAcceso,
} from "@/lib/admin/labels";

type Datos = {
  fuente: "resumen" | "detalle";
  grano: "dia" | "hora";
  por: string;
  desde: string;
  hasta: string;
  cubos: string[];
  series: { key: string; valores: number[]; total: number }[];
  otros: { valores: number[]; total: number; n: number } | null;
  total: number;
};

export const DIMENSIONES: { value: string; label: string; soloDetalle?: boolean }[] = [
  { value: "grupo", label: "Tipo de visitante" },
  { value: "clase", label: "Clase" },
  { value: "agente", label: "Bot" },
  { value: "ua", label: "User-agent", soloDetalle: true },
  { value: "status_familia", label: "Estado (2xx…)" },
  { value: "status", label: "Código", soloDetalle: true },
  { value: "recurso", label: "Recurso" },
  { value: "pagina", label: "Tipo de página", soloDetalle: true },
  { value: "ruta", label: "Ruta", soloDetalle: true },
  { value: "verificacion", label: "Verificación" },
  { value: "pais", label: "País" },
  { value: "asistente", label: "Asistente" },
];

const CLASES_DE_GRUPO: Record<string, string> = Object.fromEntries(
  (Object.keys(GRUPO_ACCESO) as GrupoAcceso[]).map((g) => [
    g,
    Object.entries(ACCESO_CLASE).filter(([, v]) => v.grupo === g).map(([k]) => k).join(","),
  ]),
);

/** Un user-agent en algo legible: el bot que se declara, o sistema · navegador versión.
 * Casi todos empiezan por «Mozilla/5.0 (Windows NT 10.0; Win64; x64)…» y recortados
 * eran indistinguibles en la leyenda. El completo va en el título (pasar el ratón). */
export function resumirUa(ua: string): string {
  if (!ua) return "Sin user-agent";
  const bot = ua.match(/compatible;\s*([A-Za-z][\w.-]*?)(?:\/[\d.]+)?[;)]/);
  if (bot && !/^MSIE/.test(bot[1])) return bot[1];
  const android = ua.match(/Android ([\d.]+)/);
  const so = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) ? "iPad" : android ? `Android ${android[1]}`
    : /Windows NT/.test(ua) ? "Windows" : /Mac OS X/.test(ua) ? "Mac" : /CrOS/.test(ua) ? "ChromeOS"
    : /Linux/.test(ua) ? "Linux" : "";
  const nav: [RegExp, string][] = [
    [/Edg\w*\/(\d+)/, "Edge"], [/OPR\/(\d+)/, "Opera"], [/SamsungBrowser\/(\d+)/, "Samsung"],
    [/Firefox\/(\d+)/, "Firefox"], [/FxiOS\/(\d+)/, "Firefox"], [/CriOS\/(\d+)/, "Chrome"],
    [/GSA\/(\d+)/, "App de Google"], [/Instagram ([\d]+)/, "Instagram"], [/FBAV\/(\d+)/, "Facebook"],
    [/Chrome\/(\d+)/, "Chrome"], [/Version\/(\d+)[\d.]* (?:Mobile\/\S+ )?Safari/, "Safari"],
  ];
  for (const [re, nombre] of nav) {
    const m = ua.match(re);
    if (m) return so ? `${so} · ${nombre} ${m[1]}` : `${nombre} ${m[1]}`;
  }
  const primero = ua.split(/[\s/;(]/)[0];
  return so ? `${so} · ${primero}` : ua.slice(0, 40);
}

function etiqueta(por: string, k: string): string {
  switch (por) {
    case "grupo": return GRUPO_ACCESO[k as GrupoAcceso]?.label ?? (k === "propio" ? "Propio" : k);
    case "clase": return ACCESO_CLASE[k]?.label ?? k;
    case "recurso": return ACCESO_RECURSO[k] ?? k;
    case "verificacion": return k ? ACCESO_VERIFICACION[k]?.label ?? k : "Persona / no aplica";
    case "asistente": return k ? ACCESO_ASISTENTE[k] ?? k : "Sin asistente";
    case "pais": return k || "Desconocido";
    case "pagina": return k || "No es una página";
    case "ua": return resumirUa(k);
    default: return k;
  }
}

/** El filtro del explorador que deja solo esa serie, o null si no hay uno. */
function filtroDe(por: string, k: string): Record<string, string> | null {
  switch (por) {
    case "grupo": return CLASES_DE_GRUPO[k] ? { clase: CLASES_DE_GRUPO[k] } : null;
    case "clase": return { clase: k };
    case "agente": return k === "Personas" ? { clase: "persona_probable" } : { agente: k };
    case "status_familia":
    case "status": return { status: k };
    case "recurso": return { recurso: k };
    case "ruta": return { path: `=${k}` };
    case "ua": return k ? { ua: k } : null;
    case "verificacion": return k ? { verificacion: k } : null;
    case "pais": return k ? { pais: k } : null;
    case "asistente": return k ? { asistente: k } : null;
    case "pagina": return k ? { pagina: k } : null;
    default: return null;
  }
}

const RUTA = "/biblioteca/admin/accesos";

export default async function Grafica({
  titulo,
  help,
  sp,
  filtros,
  porDefecto = "grupo",
  param = "por",
  alFiltrar = "explorador",
  alto = 220,
}: {
  titulo: string;
  help?: string;
  /** Los parámetros de la URL actual: los enlaces los conservan. */
  sp: Record<string, string | undefined>;
  /** Filtros de la gráfica, con los nombres del explorador (desde, hasta, clase…). */
  filtros: Record<string, string | undefined>;
  porDefecto?: string;
  /** Parámetro de la URL que guarda la dimensión (dos gráficas en una vista, dos nombres). */
  param?: string;
  /** Pulsar una serie filtra en esta misma vista (explorador) o lleva al explorador. */
  alFiltrar?: "aqui" | "explorador";
  alto?: number;
}) {
  const por = DIMENSIONES.some((d) => d.value === sp[param]) ? sp[param]! : porDefecto;
  const activos = Object.fromEntries(Object.entries(filtros).filter(([, v]) => v)) as Record<string, string>;
  const qs = new URLSearchParams({ ...activos, por, grano: sp.grano ?? "auto" });
  let d: Datos | null = null;
  try {
    d = await apiFetch<Datos>(`/admin/accesos/serie?${qs}`);
  } catch {
    d = null;
  }

  // Un enlace que conserva la URL actual y aplica los cambios (undefined quita).
  const aqui = (cambios: Record<string, string | undefined>) => {
    const p = new URLSearchParams(Object.entries(sp).filter(([, v]) => v) as [string, string][]);
    for (const [k, v] of Object.entries(cambios)) {
      if (v === undefined) p.delete(k);
      else p.set(k, v);
    }
    p.delete("offset");
    return `${RUTA}?${p}`;
  };
  const alExplorador = (extra: Record<string, string>) =>
    `${RUTA}?${new URLSearchParams({ vista: "explorador", ...activos, ...extra, por })}`;

  const selector = (
    <div className="mb-3 flex flex-wrap items-center gap-1.5 text-sm">
      <span className="mr-1 text-ink-faint">Ver por</span>
      {DIMENSIONES.map((o) => (
        <Link key={o.value} href={aqui({ [param]: o.value })} scroll={false} className={filterClass(por === o.value)}
              title={o.soloDetalle ? "Sale del detalle: solo los últimos 30 días" : undefined}>
          {o.label}
        </Link>
      ))}
      <span className="ml-3 mr-1 text-ink-faint">Barras de</span>
      {(["auto", "dia", "hora"] as const).map((g) => (
        <Link key={g} href={aqui({ grano: g === "auto" ? undefined : g })} scroll={false}
              className={filterClass((sp.grano ?? "auto") === g)}>
          {{ auto: "automático", dia: "día", hora: "hora" }[g]}
        </Link>
      ))}
    </div>
  );

  if (!d) {
    return (
      <Section title={titulo} help={help}>
        {selector}
        <EmptyState>No se pudo cargar la gráfica.</EmptyState>
      </Section>
    );
  }

  const colores = d.por === "grupo"
    ? Object.fromEntries(d.series.map((s) => [s.key, GRUPO_ACCESO[s.key as GrupoAcceso]?.color ?? COLOR_OTROS]))
    : coloresEnOrden(d.series.map((s) => s.key));
  const series: Serie[] = d.series.map((s) => {
    const f = filtroDe(d!.por, s.key);
    return {
      key: s.key,
      label: etiqueta(d!.por, s.key),
      titulo: d!.por === "ua" || d!.por === "ruta" ? s.key || undefined : undefined,
      color: colores[s.key],
      valores: s.valores,
      href: f ? (alFiltrar === "aqui" ? aqui(f) : alExplorador(f)) : undefined,
    };
  });
  const vistas = new Map<string, number>();
  for (const s of series) {
    const n = (vistas.get(s.label) ?? 0) + 1;
    vistas.set(s.label, n);
    if (n > 1) s.label = `${s.label} (${n})`;
  }
  if (d.otros) {
    series.push({ key: "__otros__", label: `Otros (${cifra(d.otros.n)})`, color: COLOR_OTROS, valores: d.otros.valores });
  }
  const porHoras = d.grano === "hora";
  // Pulsar un día baja a ese día por horas (en esta vista); por horas no hay más abajo.
  const hrefDia = porHoras ? undefined : (dia: string) => aqui({ desde: dia, hasta: dia, grano: "hora" });
  const nota = d.fuente === "resumen"
    ? "Del resumen diario, que se guarda para siempre."
    : "Del detalle de cada petición: solo los últimos 30 días.";

  return (
    <Section title={titulo} count={cifra(d.total)} help={help}>
      {selector}
      {d.total === 0 ? (
        <EmptyState>Nada con estos filtros.</EmptyState>
      ) : (
        <BarrasApiladas dias={d.cubos} series={series} alto={alto} hrefDia={hrefDia}
                        cabecera={porHoras ? "Hora (Madrid)" : "Día (UTC)"}
                        titulo={`${titulo}, por ${DIMENSIONES.find((x) => x.value === d!.por)?.label.toLowerCase()}`} />
      )}
      <p className="mt-1 text-xs text-ink-faint">
        {nota} {porHoras ? "Cada barra es una hora de Madrid." : "Cada barra es un día UTC: púlsala para verlo por horas."}{" "}
        Pulsa una serie de la leyenda para {alFiltrar === "aqui" ? "filtrar por ella" : "verla en el explorador"}.
        {porHoras && (sp.desde || sp.hasta) && (
          <> <Link className="underline" scroll={false} href={aqui({ desde: undefined, hasta: undefined, grano: undefined })}>Volver al periodo completo</Link>.</>
        )}
      </p>
    </Section>
  );
}
