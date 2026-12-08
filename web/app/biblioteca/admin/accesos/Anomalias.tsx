import Link from "next/link";
import { apiFetch } from "@/lib/api";
import { Data, EmptyState, Metric, MetricGrid, Section, Table, filterClass, tdClass } from "@/components/admin/ui";
import { cifra } from "@/lib/admin/labels";
import type { Params } from "./page";
import Grafica from "./Grafica";

type Datos = {
  dias: number;
  errores_404: { path: string; n: number; agentes: number; clases: string }[];
  errores_5xx: { path: string; status: number; n: number; ultimo: string }[];
  suplantados: { agente: string; ip: string; pais: string | null; n: number; ultimo: string }[];
  lentas: { pagina: string; quien: string; n: number; p50: number; p95: number }[];
  escaneres: { peticiones: number; ips: number };
};
type Tamano = { tablas: { tabla: string; bytes: number; filas: number }[]; total_bytes: number; presupuesto_anual_bytes: number };

function hora(iso: string): string {
  return new Date(iso).toLocaleString("es-ES", { timeZone: "Europe/Madrid", dateStyle: "short", timeStyle: "short" });
}

function explorar(f: Record<string, string>): string {
  return `/biblioteca/admin/accesos?${new URLSearchParams({ vista: "explorador", ...f })}`;
}

export default async function Anomalias({ sp }: { sp: Params }) {
  const dias = ["1", "7", "30"].includes(sp.dias ?? "") ? sp.dias! : "7";
  let d: Datos | null = null;
  let t: Tamano | null = null;
  try {
    [d, t] = await Promise.all([
      apiFetch<Datos>(`/admin/accesos/anomalias?dias=${dias}`),
      apiFetch<Tamano>("/admin/accesos/tamano"),
    ]);
  } catch {
    d = null;
  }
  if (!d) return <EmptyState>No se pudieron cargar las anomalías.</EmptyState>;
  // Las gráficas cubren los mismos días que los botones de arriba, salvo que se haya
  // bajado a un día concreto pulsando una barra.
  const hoy = new Date();
  const desde = sp.desde ?? new Date(hoy.getTime() - (Number(dias) - 1) * 86_400_000).toISOString().slice(0, 10);
  const hasta = sp.hasta ?? hoy.toISOString().slice(0, 10);
  const utiles = "persona_probable,buscador,ia_entrenamiento,ia_busqueda,ia_usuario,agente";

  return (
    <>
      <div className="flex flex-wrap gap-2">
        {["1", "7", "30"].map((x) => (
          <Link key={x} className={filterClass(dias === x)} href={`/biblioteca/admin/accesos?vista=anomalias&dias=${x}`}>
            {x === "1" ? "Último día" : `Últimos ${x} días`}
          </Link>
        ))}
      </div>
      <MetricGrid>
        <Metric label="404 a visitantes útiles" value={cifra(d.errores_404.reduce((a, x) => a + x.n, 0))}
                tone={d.errores_404.length ? "warn" : "ok"} hint="personas, buscadores e IA (sin escáneres)" />
        <Metric label="Errores 5xx" value={cifra(d.errores_5xx.reduce((a, x) => a + x.n, 0))}
                tone={d.errores_5xx.length ? "danger" : "ok"} />
        <Metric label="Bots con IP ajena" value={cifra(d.suplantados.reduce((a, x) => a + x.n, 0))}
                tone={d.suplantados.length ? "warn" : "ok"} hint="dicen ser un bot verificable" />
        <Metric label="Escáneres y bots disfrazados" value={cifra(d.escaneres.peticiones)} hint={`desde ${cifra(d.escaneres.ips)} IPs`} />
      </MetricGrid>

      <Grafica titulo="Errores que ven personas, buscadores e IA" sp={sp} porDefecto="status" alto={180}
               filtros={{ desde, hasta, status: "error", clase: utiles }}
               help="Respuestas 4xx y 5xx, sin escáneres ni navegadores disfrazados." />

      <Grafica titulo="Bots que no vienen de donde dicen" sp={sp} porDefecto="agente" param="por_falsos" alto={160}
               filtros={{ desde, hasta, verificacion: "no_coincide" }}
               help="Dicen ser un bot verificable y su IP no está en lo que publica su operador." />

      <Section title="404 que ven personas, buscadores e IA" count={d.errores_404.length}
               help="Sin escáneres ni navegadores disfrazados: estos sí son enlaces rotos o URLs que alguien espera encontrar.">
        {d.errores_404.length ? (
          <Table head={["Ruta", "Peticiones", "Quién"]}>
            {d.errores_404.map((e) => (
              <tr key={e.path}>
                <td className={tdClass}><Link className="hover:underline" href={explorar({ path: e.path, status: "404" })}><Data className="break-all">{e.path}</Data></Link></td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(e.n)}</td>
                <td className={`${tdClass} text-xs text-ink-dim`}>{e.clases}</td>
              </tr>
            ))}
          </Table>
        ) : <EmptyState>Ninguno.</EmptyState>}
      </Section>

      <Section title="Errores del servidor (5xx)" count={d.errores_5xx.length}>
        {d.errores_5xx.length ? (
          <Table head={["Ruta", "Estado", "Peticiones", "Último"]}>
            {d.errores_5xx.map((e) => (
              <tr key={`${e.path}-${e.status}`}>
                <td className={tdClass}><Link className="hover:underline" href={explorar({ path: e.path, status: "5xx" })}><Data className="break-all">{e.path}</Data></Link></td>
                <td className={`${tdClass} font-mono text-danger`}>{e.status}</td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(e.n)}</td>
                <td className={`${tdClass} text-xs`}>{hora(e.ultimo)}</td>
              </tr>
            ))}
          </Table>
        ) : <EmptyState>Ninguno.</EmptyState>}
      </Section>

      <Section title="Bots cuya IP no es la de su operador" count={d.suplantados.length}
               help="Posible suplantación, no seguro: alguna lista publicada está incompleta (una «GoogleOther» resultó ser una caché de Google en un operador).">
        {d.suplantados.length ? (
          <Table head={["Dice ser", "IP", "País", "Peticiones", "Última"]}>
            {d.suplantados.map((s) => (
              <tr key={`${s.agente}-${s.ip}`}>
                <td className={tdClass}><Data>{s.agente}</Data></td>
                <td className={`${tdClass} font-mono text-xs`}><Link className="hover:underline" href={explorar({ ip: s.ip })}>{s.ip}</Link></td>
                <td className={`${tdClass} text-xs`}>{s.pais ?? "—"}</td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(s.n)}</td>
                <td className={`${tdClass} text-xs`}>{hora(s.ultimo)}</td>
              </tr>
            ))}
          </Table>
        ) : <EmptyState>Ninguno.</EmptyState>}
      </Section>

      <Section title="Lo que más tarda en servirse" help="Tiempo de respuesta del servidor por tipo de página (mediana y percentil 95). Solo con 10 peticiones o más.">
        {d.lentas.length ? (
          <Table head={["Tipo de página", "Quién", "Peticiones", "Mediana", "P95"]}>
            {d.lentas.map((l) => (
              <tr key={`${l.pagina}-${l.quien}`}>
                <td className={tdClass}>{l.pagina}</td>
                <td className={`${tdClass} text-ink-dim`}>{l.quien}</td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(l.n)}</td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(l.p50)} ms</td>
                <td className={`${tdClass} font-mono text-right ${l.p95 > 1000 ? "text-warn" : ""}`}>{cifra(l.p95)} ms</td>
              </tr>
            ))}
          </Table>
        ) : <EmptyState>Sin datos suficientes.</EmptyState>}
      </Section>

      {t && (
        <Section title="Tamaño en la base de datos"
                 help="El detalle con IP se borra a los 30 días; los resúmenes sin IP se quedan. Presupuesto: 500 MB al año.">
          <Table head={["Tabla", "Filas", "Tamaño"]}>
            {t.tablas.map((x) => (
              <tr key={x.tabla}>
                <td className={tdClass}><Data>{x.tabla}</Data></td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(x.filas)}</td>
                <td className={`${tdClass} font-mono text-right`}>{cifra(x.bytes / 1e6, 1)} MB</td>
              </tr>
            ))}
          </Table>
          <p className="mt-2 text-sm text-ink-dim">
            Total: <span className="font-mono">{cifra(t.total_bytes / 1e6, 1)} MB</span>
            {t.total_bytes > t.presupuesto_anual_bytes && <span className="ml-2 text-warn">por encima del presupuesto</span>}
          </p>
        </Section>
      )}
    </>
  );
}
