// «El mapa de Robe»: la parte interactiva (mapa con zoom, fichas, relato por etapas y contador).
//
// Portado del prototipo validado por David (data/estudio/homenaje/prototipo/generar_web.py) casi
// línea a línea, a propósito: es DOM imperativo sobre el esqueleto que pinta MapaRobe.tsx, y así
// lo que se probó en el prototipo es lo que corre aquí. Reglas de navegación que no hay que
// deshacer: nada abre la ficha de un lugar salvo tocar su punto; en el móvil un hito no mueve el
// mapa (queda arriba): lleva minimapa y «Ver en el mapa ↑» con botón de volver.
//
// `montar` devuelve la función que lo desmonta todo (escuchas, intervalo y lo pintado), porque en
// desarrollo React monta los efectos dos veces.
/* eslint-disable @typescript-eslint/no-explicit-any */
import { select } from "d3-selection";
import { zoom as d3zoom, zoomIdentity, zoomTransform, type ZoomTransform } from "d3-zoom";
import "d3-transition";

export type Figura = { id: string; s: string; m: string; p: string };
// Crédito de la foto de la que parte una ilustración: t = qué es, g = commons | cc0 | prensa,
// a = autor (vacío si la página no lo da), md = medio, l/lu = licencia y su URL, u = página de la
// foto, w = «foto» o «imagen», x = nota (el autor del mural).
export type Credito = { t: string; g: string; a: string; md: string; l: string; lu: string; u: string; w: string; x: string };
export type Nodo = { id: string; e: number; f: string; t: string; l: string; n: string; i: Figura[]; h: boolean; pts: string[] };
export type Concierto = { f: string; o: string; a: number | null; d: string; q: string; v: string };
export type Punto = {
  id: string; lugar: string; prov: string; pais: string; x: number; y: number; nodos: string[]; etapas: number[];
  conc: Concierto[]; setlist: number; letras: string[]; vida: boolean; grab: boolean; premio: boolean; n: number;
  i?: string; p?: string;
};
export type Etapa = { n: number; nombre: string; anios: string; intro: string; hitos: number; lugares: number };
export type Datos = {
  etapas: Etapa[]; nodos: Nodo[]; puntos: Punto[]; vive: string[]; n_espana: number; n_america: number; creditos: Credito[];
  base: { provincias: string[]; canarias: string[]; america: string[]; recuadro_canarias: number[]; recuadro_america: number[] };
};

const d3 = { select, zoom: d3zoom, zoomIdentity, zoomTransform };

export function montar(D: Datos): () => void {
  const W = window as unknown as { MAPA_SIN_ANIM?: boolean; MAPA_HOY?: string };
  const disposers: (() => void)[] = [];
  const escuchar = (t: EventTarget, ev: string, fn: EventListener) => {
    t.addEventListener(ev, fn);
    disposers.push(() => t.removeEventListener(ev, fn));
  };
  let avisoT: ReturnType<typeof setTimeout> | undefined;
  // La cabecera de la web es sticky (z-40): lo que aquí es sticky tiene que quedar debajo de ella
  const raiz = document.querySelector(".mapa-robe") as HTMLElement;
  const medirCabecera = () => {
    const cab = document.querySelector("header.sticky") as HTMLElement | null;
    raiz.style.setProperty("--mr-cab", (cab ? cab.offsetHeight : 0) + "px");
  };
  medirCabecera();
  escuchar(window, "resize", medirCabecera);

  const NS = "http://www.w3.org/2000/svg";
  const PT: Record<string, Punto> = Object.fromEntries(D.puntos.map((p) => [p.id, p]));
  const HOMENAJE = D.nodos.find((n) => n.h) as Nodo;
  const pad = (n: number) => String(n).padStart(2, "0");
  const plural = (n: number, a: string, b: string) => n + " " + (n === 1 ? a : b);
  const estado: { etapa: number; abierto: string | null; punto: string | null; marcados: string[]; volverA: string | null } =
    { etapa: 0, abierto: null, punto: null, marcados: [], volverA: null };
  const $ = (id: string) => document.getElementById(id) as HTMLElement;
  const el = (tag: string, attrs: Record<string, any> = {}, ...hijos: any[]): HTMLElement => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "on") for (const [ev, fn] of Object.entries(v as Record<string, EventListener>)) e.addEventListener(ev, fn);
      else if (k === "class") e.className = v;
      else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : String(v));
    }
    for (const h of hijos.flat()) if (h !== null && h !== undefined && h !== false) e.append(h.nodeType ? h : document.createTextNode(h));
    return e;
  };
  const svgEl = (tag: string, attrs: Record<string, string | number> = {}): SVGElement => { const e = document.createElementNS(NS, tag) as SVGElement; for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v)); return e; };
  const ETAPAS: Record<number, [number, number]> = { 1: [0, 1986], 2: [1987, 1989], 3: [1990, 1993], 4: [1994, 1998], 5: [1999, 2012], 6: [2013, 2025], 7: [2026, 2100] };
  const enEtapa = (a: number | null, e: number) => a != null && a >= ETAPAS[e][0] && a <= ETAPAS[e][1];
  const tactil = window.matchMedia("(pointer: coarse)").matches;
  const estrecho = () => window.matchMedia("(max-width: 1023px)").matches;   // mapa arriba, no fijo

  // ---------- contador: «Día X después de Robe», en hora de Madrid, y distinto los 10 de diciembre ----------
  const MUERTE = Date.UTC(2025, 11, 10);
  const NUM = ["", "un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"];
  function hoyMadrid() {
    const ahora = W.MAPA_HOY ? new Date(W.MAPA_HOY) : new Date();
    const [y, m, d] = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Madrid", year: "numeric", month: "2-digit", day: "2-digit" })
      .format(ahora).split("-").map(Number);
    return { y, m, d, utc: Date.UTC(y, m - 1, d) };
  }
  function cuenta() {
    const h = hoyMadrid();
    const dias = Math.round((h.utc - MUERTE) / 86400000);
    const anios = h.m === 12 && h.d === 10 && h.y > 2025 ? h.y - 2025 : 0;
    return { dias, anios, txtAnios: anios ? "Hoy hace " + (NUM[anios] || anios) + (anios === 1 ? " año" : " años") : "" };
  }
  const FLOR = '<svg viewBox="-12 -12 24 24" aria-hidden="true">' +
    [0, 60, 120, 180, 240, 300].map((a) => `<ellipse rx="3.6" ry="6.6" cy="-5.6" transform="rotate(${a})" fill="#f0c53f"/>`).join("") +
    '<circle r="3.4" fill="#a8741a"/></svg>';
  function pintarContador(nodo: Element) {
    const c = cuenta();
    nodo.classList.toggle("aniversario", !!c.anios);
    nodo.innerHTML = FLOR + (c.anios ? '<span class="aniv">' + c.txtAnios + " ·</span>" : "") +
      "<span>Día</span><b>" + c.dias.toLocaleString("es-ES") + "</b><span>después de Robe</span>";
    nodo.setAttribute("aria-label", (c.anios ? c.txtAnios + ". " : "") + "Día " + c.dias + " después de Robe");
  }
  const refrescarContadores = () => document.querySelectorAll(".contador").forEach(pintarContador);
  const intervalo = setInterval(refrescarContadores, 60000);
  escuchar(document, "visibilitychange", () => { if (!document.hidden) refrescarContadores(); });

  // El subtítulo lo pinta MapaRobe.tsx (React): aquí no se toca

  // ---------- mapa ----------
  const svg = $("mapa") as unknown as SVGSVGElement;
  const capa = svgEl("g");
  svg.append(capa);
  capa.append(svgEl("rect", { width: 1000, height: 720, fill: "#0d0b0a" }));
  const tierra = (d: string) => svgEl("path", { d, fill: "#1c1714", stroke: "#3a302a", "stroke-width": 0.7, "vector-effect": "non-scaling-stroke" });
  D.base.provincias.forEach((d) => capa.append(tierra(d)));
  D.base.canarias.forEach((d) => capa.append(tierra(d)));
  D.base.america.forEach((d) => capa.append(tierra(d)));
  const recuadro = (r: number[], txt: string) => {
    capa.append(svgEl("rect", { x: r[0], y: r[1], width: r[2], height: r[3], fill: "none", stroke: "#3a302a", "vector-effect": "non-scaling-stroke" }));
    const t = svgEl("text", { x: r[0] + 8, y: r[1] + 16, "font-family": "JetBrains Mono, monospace", "font-size": 10, fill: "#8d8270", "letter-spacing": 1.5 });
    t.textContent = txt; capa.append(t);
  };
  recuadro(D.base.recuadro_canarias, "CANARIAS");
  recuadro(D.base.recuadro_america, "AMÉRICA");
  // De Madrid al recuadro de América: el salto del charco
  const mad = PT["madrid"], ra = D.base.recuadro_america;
  capa.append(svgEl("path", { d: `M${mad.x} ${mad.y} Q${mad.x + 170} ${mad.y + 40} ${ra[0] + 40} ${ra[1]}`, fill: "none", stroke: "#b08a2a", "stroke-width": 1.2, "stroke-dasharray": "2 5", "vector-effect": "non-scaling-stroke", opacity: 0.6 }));
  const rastro = svgEl("g"); capa.append(rastro);
  const capaPts = svgEl("g"); capa.append(capaPts);
  const capaRot = svgEl("g"); svg.append(capaRot);   // rótulos fuera de la capa: tamaño fijo en pantalla

  let k = 1;
  const gPts: Record<string, SVGElement> = {};
  const radioConc = (n: number) => (n ? 2.2 + 1.35 * Math.sqrt(n) : 0);
  function concDe(p: Punto) { return estado.etapa ? p.conc.filter((c) => enEtapa(c.a, estado.etapa)).length : p.n; }
  function activo(p: Punto) { return !estado.etapa || p.etapas.includes(estado.etapa); }

  function dibujarPuntos() {
    capaPts.replaceChildren(); rastro.replaceChildren();
    // casas, en orden, con el trazo ocre
    const casas = D.vive.map((id) => PT[id]).filter(Boolean);
    for (let i = 1; i < casas.length; i++) {
      const a = casas[i - 1], b = casas[i];
      if (estado.etapa && !b.etapas.includes(estado.etapa)) continue;
      rastro.append(svgEl("path", { d: `M${a.x} ${a.y} Q${(a.x + b.x) / 2} ${(a.y + b.y) / 2 - 40} ${b.x} ${b.y}`, fill: "none", stroke: "#b08a2a", "stroke-width": 2, "stroke-dasharray": "2 6", "stroke-linecap": "round", "vector-effect": "non-scaling-stroke" }));
    }
    const orden = [...D.puntos].sort((a, b) => (Number(activo(a)) - Number(activo(b))) || (concDe(b) - concDe(a)));
    for (const p of orden) {
      const g = svgEl("g", { class: "pt", transform: `translate(${p.x} ${p.y})`, tabindex: 0, role: "button", "aria-label": p.lugar + (p.pais === "España" ? ", " + p.prov : ", " + p.pais) });
      const s = svgEl("g", { class: "esc" }); g.append(s);
      s.append(svgEl("circle", { class: "hit", r: tactil ? 13 : 9 }));
      if (!activo(p)) {
        s.append(svgEl("circle", { r: 2.4, fill: "#4a3f38" }));
      } else {
        const n = concDe(p);
        if (n) s.append(svgEl("circle", { r: radioConc(n), fill: "#a83a3a", "fill-opacity": 0.75, stroke: "#e85050", "stroke-width": 0.8 }));
        else if (!(p.vida || p.grab || p.premio || p.letras.length)) s.append(svgEl("circle", { r: 2.4, fill: "none", stroke: "#e85050", "stroke-width": 0.8 }));
        if (p.vida) s.append(svgEl("circle", { r: 6.5, fill: "#b08a2a", stroke: "#0d0b0a", "stroke-width": 1.5 }));
        if (p.nodos.includes(HOMENAJE.id)) {
          g.classList.add("flor");
          s.append(svgEl("circle", { r: 16, fill: "#f0c53f", opacity: 0.16 }));
          for (const a of [0, 60, 120, 180, 240, 300]) s.append(svgEl("ellipse", { class: "petalo", rx: 3.8, ry: 7, cy: -6, transform: `rotate(${a})` }));
          s.append(svgEl("circle", { r: 3.6, fill: "#a8741a" }));
        }
        if (p.grab) s.append(svgEl("rect", { x: -5, y: -5, width: 10, height: 10, fill: "none", stroke: "#ede4d3", "stroke-width": 1.6 }));
        if (p.premio) s.append(svgEl("path", { d: "M0 -9L6 0L0 9L-6 0Z", fill: "none", stroke: "#ede4d3", "stroke-width": 1.4 }));
        if (p.letras.length) s.append(svgEl("circle", { r: 11, fill: "none", stroke: "#b08a2a", "stroke-width": 1.2, "stroke-dasharray": "3 3" }));
      }
      s.append(svgEl("circle", { class: "anillo", r: 15 }));
      g.addEventListener("click", (ev) => { ev.stopPropagation(); abrirPunto(p.id); });
      g.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); abrirPunto(p.id); } });
      if (estado.punto === p.id || estado.marcados.includes(p.id)) g.classList.add("sel");
      capaPts.append(g); gPts[p.id] = g;
    }
    escalar();
  }

  // Los puntos crecen poco al ampliar (si no, Madrid taparía media provincia)
  function escalar() {
    const f = 1 / Math.pow(k, 0.75);
    for (const g of Array.from(capaPts.children)) (g.firstChild as SVGElement).setAttribute("transform", `scale(${f})`);
    rotular();
  }

  function prioridad(p: Punto) {
    const n = concDe(p);
    if (estado.marcados.includes(p.id)) return -2e9;
    if (p.nodos.includes(HOMENAJE.id)) return -1e9;
    return (p.vida ? 0 : (p.grab || p.premio) ? 1 : p.nodos.length ? 2 : 3) * 10000 - n;
  }
  function rotular() {
    capaRot.replaceChildren();
    const t = d3.zoomTransform(svg);
    const px = svg.getBoundingClientRect().width / 1000 || 1;   // px de pantalla por unidad del lienzo
    const fs = (tactil ? 12 : 11) / px, h = fs * 1.15;
    const pequeno = px < 0.6;  // lienzo de menos de 600 px de ancho: móvil
    const umbral = k >= 4 ? 1 : k >= 2 ? (pequeno ? 6 : 2) : (pequeno ? 999 : estado.etapa ? 2 : 6);
    const puestos: number[][] = [];
    const choca = (b: number[]) => puestos.some((o) => !(b[2] < o[0] || b[0] > o[2] || b[3] < o[1] || b[1] > o[3]));
    const cand = D.puntos.filter((p) => estado.marcados.includes(p.id) || (p.nodos.includes(HOMENAJE.id) && (activo(p) || !estado.etapa)) || activo(p) && (p.vida || p.grab || p.premio || (p.nodos.length && !pequeno) || concDe(p) >= umbral || k >= 6))
      .sort((a, b) => prioridad(a) - prioridad(b));
    for (const p of cand) {
      const x = t.applyX(p.x), y = t.applyY(p.y);
      if (x < 0 || x > 1000 || y < 0 || y > 720) continue;
      const w = p.lugar.length * fs * 0.62 + 2 / px;
      const d = 10 / px;
      for (const [dx, dy, anc] of [[d, fs * 0.38, "start"], [-d, fs * 0.38, "end"], [0, -d, "middle"], [0, d + fs * 0.8, "middle"]] as [number, number, string][]) {
        const X = x + dx, Y = y + dy;
        const x0 = anc === "start" ? X : anc === "end" ? X - w : X - w / 2;
        const caja = [x0, Y - h + 2 / px, x0 + w, Y + 2 / px];
        if (caja[0] < 2 || caja[2] > 998 || choca(caja)) continue;
        puestos.push(caja);
        const tx = svgEl("text", { class: "rot", x: X, y: Y, "text-anchor": anc, "font-size": fs, "stroke-width": 3 / px, "letter-spacing": 0.5 / px });
        tx.textContent = p.lugar; capaRot.append(tx);
        break;
      }
    }
  }

  const zoom = d3.zoom<SVGSVGElement, unknown>().scaleExtent([1, 14]).translateExtent([[0, 0], [1000, 720]])
    .filter((ev: any) => {
      if (ev.type === "wheel") return ev.ctrlKey || ev.metaKey;
      if (ev.type === "touchstart") return ev.touches.length > 1 || k > 1;
      return !ev.button;
    })
    .on("zoom", (ev: { transform: ZoomTransform }) => {
      capa.setAttribute("transform", ev.transform.toString());
      const nk = ev.transform.k;
      if (nk !== k) { k = nk; escalar(); } else rotular();
      $("marco").classList.toggle("ampliado", k > 1.01);
    });
  const sel = d3.select(svg).call(zoom).on("dblclick.zoom", null);
  sel.on("wheel.aviso", (ev: WheelEvent) => { if (!(ev.ctrlKey || ev.metaKey)) avisar(true); });
  const sinAnim = () => W.MAPA_SIN_ANIM || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const irZoom = (t: ZoomTransform) => (sinAnim() ? sel.call(zoom.transform, t) : sel.transition().duration(450).call(zoom.transform, t));
  const porFactor = (f: number) => {
    // con un lugar abierto, el zoom se hace sobre él (en coordenadas del lienzo, como las del puntero)
    let c: [number, number] | undefined;
    if (estado.punto) { const t = d3.zoomTransform(svg), p = PT[estado.punto]; c = [t.applyX(p.x), t.applyY(p.y)]; }
    return sinAnim() ? sel.call(zoom.scaleBy, f, c) : sel.transition().duration(300).call(zoom.scaleBy, f, c);
  };
  const centrar = (x: number, y: number, kk: number) => irZoom(d3.zoomIdentity.translate(500 - x * kk, 360 - y * kk).scale(kk));
  $("z-mas").onclick = () => porFactor(1.8);
  $("z-menos").onclick = () => porFactor(1 / 1.8);
  $("z-reset").onclick = () => irZoom(d3.zoomIdentity);
  $("z-am").onclick = () => { const r = D.base.recuadro_america; const kk = Math.min(1000 / r[2], 720 / r[3]) * 0.92; centrar(r[0] + r[2] / 2, r[1] + r[3] / 2, kk); };
  function avisar(fuerte: boolean) {
    const a = $("aviso");
    a.textContent = tactil ? "PELLIZCA CON DOS DEDOS PARA AMPLIAR · TOCA UN PUNTO" : "CTRL O ⌘ + RUEDA PARA AMPLIAR · PINCHA UN PUNTO";
    a.style.color = fuerte ? "var(--papel)" : "";
    clearTimeout(avisoT); if (fuerte) avisoT = setTimeout(() => (a.style.color = ""), 1500);
  }
  avisar(false);
  escuchar(window, "resize", () => rotular());

  // ---------- ficha de un lugar ----------
  const ficha = $("ficha");
  function aplicarSel() {
    for (const [id, g] of Object.entries(gPts)) g.classList.toggle("sel", id === estado.punto || estado.marcados.includes(id));
    rotular();
  }
  function cerrarFicha() {
    const estaba = !ficha.hidden;
    ficha.hidden = true; $("velo").hidden = true;
    estado.punto = null;
    aplicarSel();
    if (estaba) mostrarVolver();
  }
  svg.addEventListener("click", () => cerrarFicha());
  $("velo").addEventListener("click", () => cerrarFicha());
  escuchar(document, "keydown", (ev) => { if ((ev as KeyboardEvent).key === "Escape" && !ficha.hidden) cerrarFicha(); });

  function abrirPunto(id: string) {
    estado.punto = id;
    const p = PT[id];
    aplicarSel();
    $("volver").hidden = true;
    const hitos = p.nodos.map((nid) => D.nodos.find((n) => n.id === nid)).filter(Boolean) as Nodo[];
    const partes = [
      el("button", { type: "button", class: "cerrar", "aria-label": "Cerrar", on: { click: cerrarFicha } }, "×"),
      el("div", { class: "etq", style: "color: var(--suave)" }, p.pais === "España" ? (p.prov === p.lugar ? "Provincia de " + p.prov : p.prov) : p.pais),
      el("h3", { id: "ficha-tit" }, p.lugar),
    ];
    if (p.i) partes.push(el("figure", {}, el("img", { src: p.i, alt: p.p, loading: "lazy" }), el("figcaption", {}, p.p)));
    if (hitos.length) partes.push(el("div", {},
      el("div", { class: "etq" }, "Lo que pasó aquí"),
      el("ul", {}, hitos.map((n) => el("li", {}, el("button", { type: "button", class: "hito-btn", on: { click: () => irAHito(n.id) } },
        el("span", { class: "f" }, n.f), el("span", { class: "t" }, n.t)))))));
    if (p.letras.length) partes.push(el("div", {},
      el("div", { class: "etq" }, "En sus letras"),
      el("p", {}, "Lo nombra" + (p.letras.length > 1 ? "n " : " ") + p.letras.map((c) => "«" + c + "»").join(", ").replace(/, ([^,]*)$/, " y $1") + ".")));
    if (p.conc.length) {
      const enE = estado.etapa ? p.conc.filter((c) => enEtapa(c.a, estado.etapa)).length : null;
      const caja = el("div", {});
      caja.append(el("div", { class: "etq" }, plural(p.conc.length, "concierto", "conciertos") + (enE !== null && enE !== p.conc.length ? " · " + enE + " en esta etapa" : "")));
      const lista = el("div", {});
      const pintar = (todos: boolean) => {
        lista.replaceChildren();
        const ver = todos ? p.conc : p.conc.slice(0, 8);
        let anio: string | number | null = null;
        for (const c of ver) {
          const a = c.f ? c.a : (c.a ? c.a + " · sin día" : "Sin fecha");
          if (a !== anio) { lista.append(el("div", { class: "anio" }, String(a))); anio = a; }
          const q = /robe/i.test(c.q) && !/extremoduro/i.test(c.q) ? "ROBE" : (/extremoduro/i.test(c.q) ? "" : "");
          lista.append(el("div", { class: "conc" }, c.f ? el("b", {}, c.f.toUpperCase() + "  ") : null, c.d || "Recinto sin identificar", q ? el("span", { class: "q" }, "  · " + q) : null));
        }
        if (!todos && p.conc.length > 8) lista.append(el("button", { type: "button", class: "mas", on: { click: () => pintar(true) } }, "VER LOS " + p.conc.length + " →"));
      };
      pintar(false);
      caja.append(lista); partes.push(caja);
    }
    if (p.setlist) partes.push(el("div", { class: "q" }, p.setlist + " SETLISTS EN SETLIST.FM"));
    ficha.replaceChildren(...partes);
    ficha.hidden = false;
    $("velo").hidden = !estrecho();
    ficha.scrollTop = 0;
  }

  // ---------- relato ----------
  const suave = () => (sinAnim() ? "auto" : "smooth");
  function irA(n: number) {
    estado.etapa = n; estado.abierto = null; estado.marcados = []; estado.volverA = null;
    $("volver").hidden = true;
    cerrarFicha(); pintar();
    if (k > 1.01) irZoom(d3.zoomIdentity);
    const c = document.querySelector(".mapa-robe .cuerpo");
    if (c && c.getBoundingClientRect().top < 0) c.scrollIntoView({ block: "start" });
  }
  // Desde la ficha de un lugar o desde el homenaje: abre el hito en su etapa
  function irAHito(id: string) {
    const n = D.nodos.find((x) => x.id === id) as Nodo;
    estado.volverA = null; $("volver").hidden = true;
    cerrarFicha();
    estado.etapa = n.e; estado.abierto = id; estado.marcados = n.pts; pintar();
    const li = document.querySelector(`li[data-id="${id}"]`);
    if (li) li.scrollIntoView({ block: "start", behavior: suave() });
    if (!estrecho()) centrarEn(n);
  }
  // Solo en el móvil (el mapa queda arriba): sube al mapa, lo centra y deja un botón para volver
  function verEnMapa(n: Nodo) {
    estado.marcados = n.pts; aplicarSel(); centrarEn(n);
    if (estrecho()) {
      $("marco").scrollIntoView({ block: "center", behavior: suave() });
      estado.volverA = n.id; mostrarVolver();
    }
  }
  function mostrarVolver() {
    const b = $("volver"), n = estado.volverA && D.nodos.find((x) => x.id === estado.volverA);
    if (!n || !estrecho()) { b.hidden = true; return; }
    b.textContent = "↓ Volver · " + n.t;
    b.hidden = false;
  }
  $("volver").addEventListener("click", () => {
    const li = document.querySelector(`li[data-id="${estado.volverA}"]`);
    estado.volverA = null; $("volver").hidden = true;
    if (li) li.scrollIntoView({ block: "start", behavior: suave() });
  });
  function centrarEn(n: Nodo) {
    if (!n.pts.length) return;
    const ps = n.pts.map((id) => PT[id]);
    if (ps.length === 1) {
      const p = ps[0], t = d3.zoomTransform(svg);
      const x = t.applyX(p.x), y = t.applyY(p.y);
      if (k < 2.5 || x < 60 || x > 940 || y < 60 || y > 660) centrar(p.x, p.y, Math.max(k, 3));
    } else {
      const xs = ps.map((p) => p.x), ys = ps.map((p) => p.y);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const kk = Math.min(8, 1000 / (x1 - x0 + 140), 720 / (y1 - y0 + 140));
      centrar((x0 + x1) / 2, (y0 + y1) / 2, kk);
    }
  }

  function miniMapa(n: Nodo) {
    const ps = n.pts.map((id) => PT[id]).filter(Boolean);
    if (!ps.length) return null;
    const xs = ps.map((p) => p.x), ys = ps.map((p) => p.y);
    const w = Math.min(1000, Math.max(Math.max(...xs) - Math.min(...xs) + 140, 320)), h = Math.min(720, w / 2.3);
    const cx = (Math.max(...xs) + Math.min(...xs)) / 2, cy = (Math.max(...ys) + Math.min(...ys)) / 2;
    const vx = Math.max(0, Math.min(1000 - w, cx - w / 2)), vy = Math.max(0, Math.min(720 - h, cy - h / 2));
    const s = svgEl("svg", { class: "mini", viewBox: `${vx} ${vy} ${w} ${h}`, role: "button", tabindex: 0,
      "aria-label": "Ver " + ps.map((p) => p.lugar).join(", ") + " en el mapa grande" });
    s.append(svgEl("rect", { x: 0, y: 0, width: 1000, height: 720, fill: "#0d0b0a" }));
    for (const d of [...D.base.provincias, ...D.base.canarias, ...D.base.america])
      s.append(svgEl("path", { d, fill: "#1c1714", stroke: "#3a302a", "stroke-width": 0.7, "vector-effect": "non-scaling-stroke" }));
    const u = w / 360;   // unidades del lienzo por píxel, a lo ancho de un móvil
    for (const p of ps) {
      s.append(svgEl("circle", { cx: p.x, cy: p.y, r: 9 * u, fill: "none", stroke: "#ede4d3", "stroke-width": 1.4, "vector-effect": "non-scaling-stroke" }));
      s.append(svgEl("circle", { cx: p.x, cy: p.y, r: 4.5 * u, fill: "#e85050" }));
      if (ps.length <= 4) {
        const t = svgEl("text", { x: p.x + 13 * u, y: p.y + 4 * u, class: "rot", "font-size": 12 * u, "stroke-width": 3 * u, "letter-spacing": 0.5 * u });
        t.textContent = p.lugar; s.append(t);
      }
    }
    const ir = (ev: Event) => { ev.stopPropagation(); verEnMapa(n); };
    s.addEventListener("click", ir);
    s.addEventListener("keydown", (ev: KeyboardEvent) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); ir(ev); } });
    return s;
  }

  function bloqueHomenaje(enPortada: boolean) {
    const n = HOMENAJE;
    const despues = D.nodos.filter((x) => x.e === 7);
    const retrato = n.i[0];
    const lista = el("div", { class: "despues-col" },
      el("div", { class: "etq", style: "color: var(--amarillo)" }, "Desde entonces"),
      el("div", { class: "despues" }, despues.map((x) => el("button", { type: "button", on: { click: () => irAHito(x.id) } },
        el("span", { class: "f" }, x.f), el("span", { class: "t" }, x.t)))));
    const texto = el("div", { class: "texto" },
      el("div", { class: "fecha" }, "10 · 12 · 2025"),
      el(enPortada ? "h2" : "h3", { id: enPortada ? "homenaje-tit" : null }, n.t),
      el("div", { class: "lugar" }, "Barakaldo · Bizkaia"),
      el("p", {}, "Tenía 63 años. Este mapa es el camino que dejó, de Plasencia a Barakaldo, escenario a escenario. Flores amarillas para él."),
      el("div", { class: "contador" }),
      enPortada ? el("button", { type: "button", class: "ir", on: { click: () => irAHito(n.id) } }, "Ir a su lugar en la historia →") : null,
      enPortada ? null : lista);
    return el("section", { class: "homenaje" + (enPortada ? " ancho" : ""), "aria-labelledby": enPortada ? "homenaje-tit" : null },
      retrato ? el("figure", {}, el("img", { src: retrato.s, alt: retrato.p }), el("figcaption", {}, retrato.p)) : null,
      texto,
      enPortada ? lista : null,
      enPortada ? null : n.i.slice(1).map((f) => el("figure", { class: "secundaria" }, el("img", { src: f.s, alt: f.p, loading: "lazy" }), el("figcaption", {}, f.p))));
  }

  function pintarBase() {
    const etapa = estado.etapa;
    const actual = D.etapas.find((e) => e.n === etapa) as Etapa;
    // chips
    const nav = $("nav"); nav.replaceChildren();
    nav.append(el("button", { type: "button", class: "chip", "aria-pressed": String(etapa === 0), on: { click: () => irA(0) } }, "TODA LA VIDA"));
    for (const e of D.etapas) {
      nav.append(el("button", { type: "button", class: "chip", "aria-pressed": String(etapa === e.n), on: { click: () => irA(e.n) } },
        pad(e.n) + " · " + e.nombre + " ", el("span", { class: "anios" }, e.anios)));
    }
    const act = nav.querySelector('[aria-pressed="true"]') as HTMLElement | null;
    if (act && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = act.offsetLeft - (nav.clientWidth - act.offsetWidth) / 2;
    $("rotulo").textContent = etapa === 0
      ? "Todos los lugares · " + D.n_espana + " en España · " + D.n_america + " en América"
      : "Etapa " + pad(etapa) + " · " + plural(actual.lugares, "lugar", "lugares") + " · el resto, en gris";
    dibujarPuntos();
    // texto
    const tx = $("texto"); tx.replaceChildren();
    $("homenaje-portada").replaceChildren(...(etapa === 0 ? [bloqueHomenaje(true)] : []));
    if (etapa === 0) {
      tx.append(el("div", { style: "display:flex;flex-direction:column;gap:6px" },
        el("div", { class: "etq" }, "Siete etapas"), el("h2", { style: "font-size: clamp(30px, 3.4vw, 44px); line-height: 1.1" }, "Toda la vida"),
        el("p", { class: "intro", style: "margin-bottom: 12px" }, "Elige una etapa para ver sus lugares y lo que pasó, o " + (tactil ? "toca" : "pincha") + " cualquier punto del mapa para ver todo lo que pasó allí.")));
      tx.append(el("div", { class: "etapas-lista" }, D.etapas.map((e) =>
        el("button", { type: "button", class: "etapa-btn", on: { click: () => irA(e.n) } },
          el("span", { class: "etq" }, pad(e.n) + " · " + e.anios), el("span", { class: "nom" }, e.nombre),
          el("span", { class: "int" }, e.intro),
          el("span", { class: "res" }, plural(e.hitos, "acontecimiento", "acontecimientos").toUpperCase() + " · " + plural(e.lugares, "lugar", "lugares").toUpperCase() + " →")))));
    } else {
      tx.append(el("div", { style: "display:flex;flex-direction:column;gap:8px" },
        el("div", { class: "etq" }, "Etapa " + pad(etapa) + " · " + actual.anios),
        el("h2", { style: "font-size: clamp(30px, 3.4vw, 44px); line-height: 1.1" }, actual.nombre),
        el("p", { class: "intro" }, actual.intro),
        el("div", { class: "res-etapa" }, plural(actual.hitos, "acontecimiento", "acontecimientos").toUpperCase() + " · " + plural(actual.lugares, "lugar", "lugares").toUpperCase() +
          " · " + (tactil ? "TOCA" : "PINCHA") + " UNO PARA VERLO")));
      const ol = el("ol", { class: "hitos" });
      for (const n of D.nodos.filter((x) => x.e === etapa)) {
        if (n.h) {
          ol.append(el("li", { "data-id": n.id, class: "li-homenaje" }, bloqueHomenaje(false)));
          continue;
        }
        const abierto = estado.abierto === n.id;
        const exp = !!(n.n || n.i.length || n.pts.length);
        const toggle = () => {
          estado.abierto = abierto ? null : n.id;
          estado.marcados = abierto ? [] : n.pts;
          estado.volverA = null; $("volver").hidden = true;
          pintarHitos();
          if (!abierto && !estrecho()) centrarEn(n);   // en escritorio el mapa está a la vista; en el móvil, no se toca
        };
        const tipo = n.i.length ? (n.i.length > 1 ? n.i.length + " ILUSTRACIONES" : "ILUSTRACIÓN") : "";
        const li = el("li", { "data-id": n.id, class: (abierto ? "activo" : "") + (exp ? "" : " quieto"),
          tabindex: exp ? 0 : null, role: exp ? "button" : null, "aria-expanded": exp ? String(abierto) : null,
          on: exp ? { click: toggle, keydown: (ev: KeyboardEvent) => { if (ev.target === ev.currentTarget && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); toggle(); } } } : {} },
          el("div", { class: "hito-fila" },
            el("div", { class: "hito-txt" },
              el("div", { class: "hito-cab" }, el("span", {}, n.f), tipo ? el("span", {}, "· " + tipo) : null,
                exp ? el("span", { class: "signo" }, abierto ? "CERRAR −" : "VER +") : null),
              el("div", { class: "hito-t" }, n.t),
              n.l ? el("div", { class: "hito-l" }, n.l) : null),
            !abierto && n.i.length ? el("img", { class: "miniatura", src: n.i[0].s, alt: "", loading: "lazy" }) : null));
        if (abierto && exp) li.append(el("div", { class: "hito-det", on: { click: (ev: Event) => ev.stopPropagation() } },
          n.n ? el("p", {}, n.n) : null,
          n.i.map((f) => el("figure", {}, el("img", { src: f.s, alt: f.p, loading: "lazy" }), el("figcaption", {}, f.p))),
          n.pts.length ? miniMapa(n) : null,
          n.pts.length ? el("button", { type: "button", class: "ver-mapa", on: { click: () => verEnMapa(n) } },
            estrecho() ? "VER EN EL MAPA ↑" : "CENTRAR EN EL MAPA ←") : null,
          el("button", { type: "button", class: "ver-mapa", style: "border-color: transparent; padding-left: 0; color: var(--suave)", on: { click: toggle } }, "CERRAR −")));
        ol.append(li);
      }
      tx.append(ol);
      const ant = etapa > 1 ? D.etapas[etapa - 2] : null, sig = etapa < 7 ? D.etapas[etapa] : null;
      tx.append(el("div", { class: "pasos" },
        el("button", { type: "button", on: { click: () => (ant ? irA(ant.n) : irA(0)) } }, ant ? "← " + pad(ant.n) + " · " + ant.nombre.toUpperCase() : "← TODA LA VIDA"),
        sig ? el("button", { type: "button", style: "text-align:right", on: { click: () => irA(sig.n) } }, pad(sig.n) + " · " + sig.nombre.toUpperCase() + " →") : null));
    }
  }
  function pintar() { pintarBase(); refrescarContadores(); }
  function pintarHitos() { const y = window.scrollY; pintar(); window.scrollTo(0, y); }

  if (!estrecho()) ($("leyenda-caja") as HTMLDetailsElement).open = true;
  $("pie").append(
    "Ilustraciones de Entre Interiores. Contornos: Natural Earth (dominio público) y provincias de click_that_hood. ",
    "Parte de los conciertos procede de ", el("a", { href: "https://www.setlist.fm/", target: "_blank", rel: "noopener" }, "setlist.fm"), ". ",
    "Lo que han contado los medios del homenaje, en ", el("a", { href: "/en-los-medios" }, "En los medios"), ".");
  pintar();

  return () => {
    disposers.forEach((d) => d());
    clearInterval(intervalo);
    clearTimeout(avisoT);
    sel.on(".zoom", null).on("wheel.aviso", null);
    (svg as any).__zoom = d3.zoomIdentity;   // si no, al volver a montar el zoom arranca con la escala vieja
    while (svg.lastChild && svg.lastChild.nodeName !== "title") svg.lastChild.remove();
    // Al navegar a otra página, React ya ha quitado este HTML cuando corre la limpieza:
    // `getElementById` devuelve null y `null.replaceChildren()` tumbaba la navegación
    // entera («Application error» al pulsar la portada desde el homenaje, 03-12-2026).
    // Solo hay que limpiar lo que siga en la página (al volver a montar, p. ej.).
    const enPagina = (id: string) => document.getElementById(id);
    for (const id of ["nav", "texto", "ficha", "homenaje-portada", "pie", "contador-cab", "aviso", "rotulo"]) enPagina(id)?.replaceChildren();
    if (ficha) ficha.hidden = true;
    for (const id of ["velo", "volver"]) { const e = enPagina(id); if (e) e.hidden = true; }
  };
}
