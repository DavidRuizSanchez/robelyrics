import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import PublicFooter from "@/components/PublicFooter";
import PublicHeader from "@/components/PublicHeader";
import kit from "@/components/prensa/kit-mapa-robe.json";

// Página de prensa del homenaje: lo que enlazan los correos de la campaña del
// primer aniversario. Los ficheros viven en `public/prensa/mapa-de-robe/` y el
// índice (`kit-mapa-robe.json`) lo escribe `api/scripts/pr/build_press_kit.py`:
// una carpeta de `public/` no tiene página propia y su URL daba 404.
// Fuera del sitemap y con noindex: es material para medios, no contenido.

const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL || "https://entreinteriores.com";
const BASE = "/prensa/mapa-de-robe";

export const metadata: Metadata = {
  title: "Prensa · Homenaje a Robe: el mapa de su vida · Entre Interiores",
  description:
    "Mapas e ilustraciones del homenaje a Robe por el primer aniversario de su muerte, libres para publicar con su crédito.",
  alternates: { canonical: `${SITE_URL}${BASE}` },
  robots: { index: false, follow: true },
};

export default function PrensaMapaRobe() {
  return (
    <>
      <PublicHeader />
      <main className="px-4 md:px-14 py-10 md:py-14 max-w-[1040px] mx-auto">
        <header className="mb-10 max-w-[760px]">
          <p className="font-mono text-[13px] tracking-[1.5px] uppercase text-accent mb-3">
            para medios
          </p>
          <h1 className="font-serif text-4xl md:text-[52px] text-ink leading-[1.02] tracking-[-1px] m-0">
            Homenaje a Robe por el primer aniversario de su muerte: el mapa de su vida
          </h1>
          <p className="mt-5 font-serif text-lg md:text-xl text-ink-dim leading-relaxed">
            Entre Interiores es una página homenaje a Robe y a Extremoduro sin ánimo de lucro.
            Estos mapas e ilustraciones se pueden publicar para hablar del homenaje, siempre
            con su crédito.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <Link
              href="/estudios/mapa-de-robe"
              data-cursor="hover"
              className="border border-[#a83a3a] bg-[#a83a3a] text-white px-5 py-3 font-serif text-[17px] hover:opacity-90"
            >
              Ver el homenaje →
            </Link>
            <a
              href={`${BASE}/${kit.zip.archivo}`}
              download
              data-cursor="hover"
              className="border border-divider hover:border-accent px-5 py-3 font-serif text-[17px] text-ink"
            >
              Descargar todo ({kit.zip.mb.toLocaleString("es-ES")} MB)
            </a>
            <a
              href={`${BASE}/CREDITOS.txt`}
              data-cursor="hover"
              className="border border-divider hover:border-accent px-5 py-3 font-serif text-[17px] text-ink"
            >
              Créditos en texto
            </a>
            <Link
              href="/en-los-medios"
              data-cursor="hover"
              className="border border-divider hover:border-accent px-5 py-3 font-serif text-[17px] text-ink"
            >
              Lo que han publicado los medios →
            </Link>
          </div>
        </header>

        <section aria-labelledby="mapas" className="mb-14">
          <h2 id="mapas" className="font-mono text-[12px] tracking-[1.5px] uppercase text-ink-dim mb-2">
            Mapas
          </h2>
          <p className="font-serif text-[15px] text-ink-dim mb-5">
            Crédito: Entre Interiores. Contornos: click_that_hood (provincias) y Natural Earth
            (dominio público).
          </p>
          <ul className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {kit.mapas.map((m) => (
              <li key={m.archivo}>
                <a
                  href={`${BASE}/${m.archivo}`}
                  data-cursor="hover"
                  className="group block border border-divider hover:border-accent transition-colors"
                >
                  <Image
                    src={`${BASE}/${m.archivo}`}
                    alt={`Mapa del homenaje: ${m.nombre}`}
                    width={1600}
                    height={1200}
                    sizes="(min-width: 768px) 250px, 50vw"
                    className="w-full h-auto"
                  />
                  <span className="block px-3 py-2 font-serif text-[15px] text-ink group-hover:text-accent">
                    {m.nombre}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="ilustraciones" className="mb-6">
          <h2 id="ilustraciones" className="font-mono text-[12px] tracking-[1.5px] uppercase text-ink-dim mb-5">
            Ilustraciones
          </h2>
          <ul className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-6">
            {kit.ilustraciones.map((i) => (
              <li key={i.archivo} className="border border-divider">
                <a href={`${BASE}/${i.archivo}`} data-cursor="hover" className="block">
                  <Image
                    src={`${BASE}/${i.archivo}`}
                    alt={i.pie}
                    width={1000}
                    height={1000}
                    sizes="(min-width: 768px) 330px, 100vw"
                    className="w-full h-auto"
                  />
                </a>
                <div className="px-4 py-3">
                  <p className="font-serif text-[16px] text-ink leading-snug m-0">{i.pie}</p>
                  <p className="mt-2 font-serif text-[13px] text-ink-dim leading-snug break-words m-0">
                    {i.credito}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </main>
      <PublicFooter />
    </>
  );
}
