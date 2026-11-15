"use client";

// «El mapa de Robe», homenaje del primer aniversario (10-12-2026).
//
// Esqueleto + isla imperativa: React pinta la estructura y el relato completo (para que esté en
// el HTML que llega del servidor), y `montar` (montar.ts) hace el mapa, las fichas y el relato
// interactivo encima. Al montar, el relato estático se oculta: el interactivo dice lo mismo.
//
// Los datos los genera `api/scripts/pr/build_mapa_robe.py`; no se editan a mano.
// HASTA EL LANZAMIENTO esto solo se ve en la vista previa del admin: no está en el registro de
// estudios (`lib/estudios.ts`), así que no sale en /estudios, ni en el sitemap, ni en la newsletter.

import { useEffect, useState } from "react";
import { montar, type Datos } from "./montar";
import "./mapa-robe.css";

const pad = (n: number) => String(n).padStart(2, "0");

export default function MapaRobe({ datos }: { datos: Datos }) {
  const [montado, setMontado] = useState(false);

  useEffect(() => {
    const desmontar = montar(datos);
    setMontado(true);
    return () => {
      desmontar();
      setMontado(false);
    };
  }, [datos]);

  return (
    <div className="mapa-robe">
      <div className="envoltorio">
        <header>
          <div className="etq" style={{ color: "var(--suave)" }}>
            Homenaje · 1962 — 2025
          </div>
          <h1>El mapa de Robe</h1>
          <p id="sub">
            Su vida en {datos.nodos.length} acontecimientos y {datos.n_espana + datos.n_america} lugares, de
            Plasencia a Barakaldo y al otro lado del charco.
          </p>
          {/* El día se calcula en el navegador, en hora de Madrid: en el servidor se quedaría viejo */}
          <div className="contador" id="contador-cab" aria-live="polite" />
        </header>
        <div id="homenaje-portada" />
        <nav aria-label="Etapas" id="nav" />
        <div className="cuerpo">
          <div className="col-mapa">
            <div className="rotulo">
              <span className="etq" id="rotulo" />
              <span className="aviso" id="aviso" />
            </div>
            <div className="marco" id="marco">
              <svg id="mapa" role="img" aria-labelledby="mapa-tit" viewBox="0 0 1000 720">
                <title id="mapa-tit">Mapa de los lugares de la vida de Robe</title>
              </svg>
              <div className="herr" role="group" aria-label="Zoom del mapa">
                <button type="button" id="z-mas" aria-label="Ampliar">+</button>
                <button type="button" id="z-menos" aria-label="Reducir">−</button>
                <button type="button" id="z-reset" aria-label="Ver el mapa entero">⟲</button>
                <button type="button" id="z-am" className="texto">AMÉRICA</button>
              </div>
            </div>
            <details className="leyenda-caja" id="leyenda-caja">
              <summary>QUÉ SIGNIFICA CADA PUNTO</summary>
              <div className="leyenda">
                <span><svg width="14" height="14"><circle cx="7" cy="7" r="5.5" fill="#a83a3a" stroke="#e85050" /></svg>TOCÓ</span>
                <span><svg width="14" height="14"><circle cx="7" cy="7" r="5.5" fill="#b08a2a" /></svg>VIVIÓ</span>
                <span><svg width="14" height="14"><rect x="2" y="2" width="10" height="10" fill="none" stroke="#ede4d3" strokeWidth="1.5" /></svg>GRABÓ</span>
                <span><svg width="14" height="14"><path d="M7 1L12 7L7 13L2 7Z" fill="none" stroke="#ede4d3" strokeWidth="1.3" /></svg>PREMIOS Y HOMENAJES</span>
                <span><svg width="14" height="14"><circle cx="7" cy="7" r="5.5" fill="none" stroke="#b08a2a" strokeDasharray="2 2" /></svg>EN SUS LETRAS</span>
                <span><svg width="14" height="14"><circle cx="7" cy="7" r="3" fill="#4a3f38" /></svg>OTRA ETAPA</span>
              </div>
            </details>
          </div>
          <div className="col-texto">
            <div className="ficha" id="ficha" hidden role="region" aria-live="polite" aria-labelledby="ficha-tit" />
            <div id="texto" />
            {/* Relato completo en el HTML del servidor: lo que lee quien llega sin JavaScript (y Google) */}
            <section hidden={montado} aria-label="Toda la vida, etapa a etapa">
              {datos.etapas.map((e) => (
                <div key={e.n} style={{ display: "flex", flexDirection: "column", gap: 8, paddingBottom: 28 }}>
                  <div className="etq">Etapa {pad(e.n)} · {e.anios}</div>
                  <h2 style={{ fontSize: "clamp(30px, 3.4vw, 44px)", lineHeight: 1.1 }}>{e.nombre}</h2>
                  <p className="intro">{e.intro}</p>
                  <ol className="hitos">
                    {datos.nodos
                      .filter((n) => n.e === e.n)
                      .map((n) => (
                        <li key={n.id}>
                          <div className="hito-cab"><span>{n.f}</span></div>
                          <div className="hito-t">{n.t}</div>
                          {n.l ? <div className="hito-l">{n.l}</div> : null}
                          {n.n ? <div className="hito-det"><p>{n.n}</p></div> : null}
                        </li>
                      ))}
                  </ol>
                </div>
              ))}
            </section>
          </div>
        </div>
        <footer id="pie" />
      </div>
      <div className="velo" id="velo" hidden />
      <button type="button" className="volver" id="volver" hidden />
    </div>
  );
}
