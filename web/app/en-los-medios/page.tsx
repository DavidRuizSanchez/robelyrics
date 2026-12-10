import type { Metadata } from "next";
import Link from "next/link";
import Breadcrumbs from "@/components/Breadcrumbs";
import PublicFooter from "@/components/PublicFooter";
import PublicHeader from "@/components/PublicHeader";
import { APARICIONES, fechaLarga } from "@/lib/medios";
import { safeJsonLd } from "@/lib/safe-json-ld";
import { asNode, breadcrumbListNode, buildGraph } from "@/lib/schema-graph";

const SITE_URL =
  process.env.NEXT_PUBLIC_SITE_URL || "https://entreinteriores.com";
const RUTA = "/en-los-medios";

export const metadata: Metadata = {
  title: "En los medios · Entrevistas y reportajes · Entre Interiores",
  description:
    "Entrevistas, reportajes y menciones de Entre Interiores y del mapa de la vida de Robe en prensa, radio y televisión.",
  alternates: { canonical: `${SITE_URL}${RUTA}` },
};

const jsonLd = {
  "@context": "https://schema.org",
  "@type": "CollectionPage",
  name: "Entre Interiores en los medios",
  url: `${SITE_URL}${RUTA}`,
  isPartOf: { "@type": "WebSite", url: SITE_URL, name: "Entre Interiores" },
  mainEntity: {
    "@type": "ItemList",
    itemListElement: APARICIONES.map((a, i) => ({
      "@type": "ListItem",
      position: i + 1,
      url: a.url,
      name: `${a.medio}${a.programa ? `, ${a.programa}` : ""}: ${a.titulo}`,
    })),
  },
};

export default function EnLosMediosPage() {
  return (
    <>
      <PublicHeader />
      <main className="px-5 md:px-14 py-10 md:py-14 max-w-[760px] mx-auto">
        <Breadcrumbs
          className="mb-8"
          items={[
            { label: "Entre Interiores", href: "/" },
            { label: "En los medios", href: RUTA },
          ]}
        />

        <header className="mb-10">
          <p className="font-mono text-[12px] tracking-[1.5px] uppercase text-accent mb-3">
            prensa · radio · televisión
          </p>
          <h1 className="font-serif text-5xl md:text-[64px] text-ink leading-[0.98] tracking-[-1.5px] m-0">
            En los medios
          </h1>
          <p className="mt-6 font-serif text-lg md:text-xl text-ink-dim leading-relaxed">
            Lo que han contado de esta web, y del{" "}
            <Link href="/estudios/mapa-de-robe" data-cursor="hover" className="text-accent hover:underline underline-offset-4">
              mapa de la vida de Robe
            </Link>
            , otros medios. De lo más reciente a lo más antiguo.
          </p>
        </header>

        <ul className="space-y-4">
          {APARICIONES.map((a) => (
            <li key={a.url}>
              <a
                href={a.url}
                target="_blank"
                rel="noopener"
                data-cursor="hover"
                className="group block border border-divider hover:border-accent px-5 py-4 transition-colors"
              >
                <span className="block font-mono text-[12px] tracking-[1px] uppercase text-accent mb-1">
                  {a.formato} · {fechaLarga(a.fecha)} ↗
                </span>
                <span className="block font-serif text-xl md:text-2xl text-ink group-hover:text-accent transition-colors leading-tight">
                  {a.medio}
                  {a.programa ? `, ${a.programa}` : ""}
                </span>
                <span className="block mt-1 font-serif italic text-[16px] text-ink-dim leading-snug">
                  {a.nota}
                  {a.minuto ? `. La entrevista empieza en el minuto ${a.minuto}.` : ""}
                </span>
              </a>
            </li>
          ))}
        </ul>

        <p className="mt-10 font-serif text-[16px] text-ink-dim leading-relaxed">
          ¿Eres periodista? Mapas e ilustraciones del homenaje, libres para publicar con su
          crédito, en la{" "}
          <Link href="/prensa/mapa-de-robe" data-cursor="hover" className="text-accent hover:underline underline-offset-4">
            página de prensa
          </Link>
          . Para lo demás,{" "}
          <a href="mailto:hola@entreinteriores.com" data-cursor="hover" className="text-accent hover:underline underline-offset-4">
            hola@entreinteriores.com
          </a>
          .
        </p>

        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: safeJsonLd(
              buildGraph([
                asNode(jsonLd),
                breadcrumbListNode(RUTA, [
                  { name: "Entre Interiores", item: "/" },
                  { name: "En los medios", item: RUTA },
                ]),
              ]),
            ),
          }}
        />
      </main>
      <PublicFooter />
    </>
  );
}
