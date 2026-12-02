// Gráficas del panel admin en SVG, sin librería (02-12-2026). Server components:
// el pasar el ratón lo da el <title> de cada marca (tooltip nativo), y cada gráfica
// trae su leyenda y su tabla plegada, para no fiar la identidad solo al color.
//
// Reglas (skill dataviz): marcas finas, 2px de hueco entre segmentos apilados,
// rejilla tenue, un solo eje, los colores siguen a la serie y nunca al orden.

import type { ReactNode } from "react";
import { cifra } from "@/lib/admin/labels";

export type Serie = { key: string; label: string; color: string; valores: number[] };

const ANCHO = 720;
const MARGEN = { arriba: 8, derecha: 8, abajo: 22, izquierda: 44 };

function ticks(max: number): number[] {
  if (max <= 0) return [0];
  const paso = Math.pow(10, Math.floor(Math.log10(max)));
  const n = max / paso;
  const unidad = n > 5 ? paso * 2 : n > 2 ? paso : paso / 2;
  const out: number[] = [];
  for (let v = 0; v <= max + 1e-9; v += unidad) out.push(Math.round(v));
  return out;
}

function etiquetaDia(iso: string): string {
  const [, m, d] = iso.split("-");
  return `${Number(d)}/${Number(m)}`;
}

export function Leyenda({ series }: { series: Pick<Serie, "key" | "label" | "color" | "valores">[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink-dim mb-2">
      {series.map((s) => (
        <li key={s.key} className="inline-flex items-center gap-1.5">
          <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />
          {s.label}
          <span className="font-mono text-xs text-ink-faint">{cifra(s.valores.reduce((a, b) => a + b, 0))}</span>
        </li>
      ))}
    </ul>
  );
}

function TablaDatos({ dias, series }: { dias: string[]; series: Serie[] }) {
  return (
    <details className="mt-2 text-sm">
      <summary className="cursor-pointer text-ink-faint hover:text-ink-dim">Ver los datos en tabla</summary>
      <div className="mt-2 overflow-x-auto rounded-md border border-divider">
        <table className="w-full text-left text-xs">
          <thead className="bg-paper-hi text-ink-dim">
            <tr>
              <th className="px-2 py-1 font-medium">Día (UTC)</th>
              {series.map((s) => (
                <th key={s.key} className="px-2 py-1 font-medium text-right">{s.label}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-divider font-mono">
            {dias.map((d, i) => (
              <tr key={d}>
                <td className="px-2 py-1">{d}</td>
                {series.map((s) => (
                  <td key={s.key} className="px-2 py-1 text-right">{cifra(s.valores[i])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** Barras apiladas por día. `alto` en unidades del viewBox (se escala al ancho). */
export function BarrasApiladas({
  dias,
  series,
  alto = 220,
  titulo,
}: {
  dias: string[];
  series: Serie[];
  alto?: number;
  titulo: string;
}) {
  const totales = dias.map((_, i) => series.reduce((a, s) => a + (s.valores[i] || 0), 0));
  const max = Math.max(1, ...totales);
  const marcas = ticks(max);
  const techo = Math.max(max, marcas[marcas.length - 1] || 1);
  const anchoUtil = ANCHO - MARGEN.izquierda - MARGEN.derecha;
  const altoUtil = alto - MARGEN.arriba - MARGEN.abajo;
  const paso = anchoUtil / Math.max(1, dias.length);
  const barra = Math.max(2, paso - 3);
  const y = (v: number) => MARGEN.arriba + altoUtil - (v / techo) * altoUtil;
  const cadaCuanto = Math.ceil(dias.length / 10);

  return (
    <figure>
      <Leyenda series={series} />
      <svg viewBox={`0 0 ${ANCHO} ${alto}`} className="w-full h-auto" role="img" aria-label={titulo}>
        {marcas.map((m) => (
          <g key={m}>
            <line x1={MARGEN.izquierda} x2={ANCHO - MARGEN.derecha} y1={y(m)} y2={y(m)}
                  stroke="currentColor" className="text-divider" strokeWidth={1} />
            <text x={MARGEN.izquierda - 6} y={y(m) + 4} textAnchor="end"
                  className="fill-ink-faint font-mono" fontSize={11}>{cifra(m)}</text>
          </g>
        ))}
        {dias.map((d, i) => {
          let base = 0;
          const x = MARGEN.izquierda + i * paso + (paso - barra) / 2;
          return (
            <g key={d}>
              {series.map((s) => {
                const v = s.valores[i] || 0;
                if (!v) return null;
                const y0 = y(base);
                const y1 = y(base + v);
                base += v;
                // 2px de hueco entre segmentos: el de abajo se recorta por arriba.
                const h = Math.max(0, y0 - y1 - 2);
                return (
                  <rect key={s.key} x={x} y={y1} width={barra} height={h} rx={1.5} fill={s.color}>
                    <title>{`${d} · ${s.label}: ${cifra(v)} (total del día ${cifra(totales[i])})`}</title>
                  </rect>
                );
              })}
              {i % cadaCuanto === 0 && (
                <text x={x + barra / 2} y={alto - 6} textAnchor="middle"
                      className="fill-ink-faint font-mono" fontSize={11}>{etiquetaDia(d)}</text>
              )}
            </g>
          );
        })}
      </svg>
      <TablaDatos dias={dias} series={series} />
    </figure>
  );
}

/** Barras horizontales para un ranking (una sola serie: el título la nombra). */
export function BarrasHorizontales({
  filas,
  color = "#3987e5",
  formato = (v: number) => cifra(v),
}: {
  filas: { label: ReactNode; valor: number; detalle?: ReactNode; key: string }[];
  color?: string;
  formato?: (v: number) => string;
}) {
  const max = Math.max(1, ...filas.map((f) => f.valor));
  return (
    <ul className="space-y-1.5">
      {filas.map((f) => (
        <li key={f.key} className="grid grid-cols-[minmax(0,14rem)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate text-ink">{f.label}</span>
          <span className="h-2.5 rounded-sm bg-paper-hi" title={`${formato(f.valor)}`}>
            <span className="block h-full rounded-sm" style={{ width: `${(f.valor / max) * 100}%`, background: color }} />
          </span>
          <span className="font-mono text-xs text-ink-dim whitespace-nowrap">
            {formato(f.valor)}
            {f.detalle && <span className="ml-2 text-ink-faint">{f.detalle}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}
