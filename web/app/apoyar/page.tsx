import type { Metadata } from "next";
import Breadcrumbs from "@/components/Breadcrumbs";
import KofiLink from "@/components/KofiLink";
import LogoBomba from "@/components/LogoBomba";
import PublicFooter from "@/components/PublicFooter";
import PublicHeader from "@/components/PublicHeader";
import { APOYAR_PATH, KOFI_LABEL } from "@/lib/apoyo";

// Pública a propósito: todos los «Apoyar» de la cabecera y el pie llevan aquí, y antes
// llevaban a /biblioteca/donar, que pide sesión. Fuera del índice, como aquella.
export const metadata: Metadata = {
  title: "Apoyar Entre Interiores",
  description: "Invítame a algo pa podé fumar en Ko-fi.",
  robots: { index: false, follow: true },
};

export default function ApoyarPage() {
  return (
    <>
      <PublicHeader />
      <main className="px-5 md:px-14 py-10 md:py-14 max-w-3xl mx-auto">
        <Breadcrumbs
          className="mb-8"
          items={[
            { label: "Entre Interiores", href: "/" },
            { label: "Apoyar", href: APOYAR_PATH },
          ]}
        />
        <div className="flex flex-col items-start gap-6 mb-8">
          <LogoBomba size={140} />
          <div className="flex items-center gap-3.5">
            <span className="block w-7 h-px bg-accent" />
            <span className="font-mono text-[13px] tracking-[2px] uppercase text-accent">
              una invitación
            </span>
          </div>
        </div>
        <h1 className="font-serif text-4xl md:text-[64px] text-ink leading-[0.97] tracking-[-1px] mb-6">
          Apoya <em className="text-accent">Entre Interiores</em>
        </h1>

        <p className="font-serif italic text-ink-dim text-lg md:text-xl leading-relaxed mb-10 max-w-2xl">
          Este es mi pequeño homenaje a Robe, siempre me sentiré en deuda eterna
          con él por todo lo que me ha dado. Entre Interiores se sostiene a base
          de embeddings e insomnio. Si este proyecto te dice algo, aunque sea un
          poquito, contribuye a que siga creciendo, verso a verso, teniendo en
          cuenta tu voz.
        </p>

        <section className="border border-divider p-7 md:p-10 mb-12">
          <p className="font-mono text-[12px] tracking-[1.5px] uppercase text-accent mb-3">
            una propina
          </p>
          <h2 className="font-serif text-2xl md:text-3xl text-ink leading-[1.1] mb-3">
            Invítame a algo pa podé fumar en Ko-fi
          </h2>
          <p className="font-serif italic text-ink-dim text-base md:text-lg leading-relaxed mb-6 max-w-2xl">
            Ko-fi permite dejar una propina puntual, de la cantidad que quieras,
            sin compromiso y sin registro obligatorio, en menos de un minuto.
          </p>
          <KofiLink
            ubicacion="apoyar"
            className="inline-block bg-accent hover:bg-accent-bright text-white font-mono text-[12px] tracking-[1.5px] uppercase px-9 py-4 transition-colors"
          >
            Invítame a algo pa podé fumar →
          </KofiLink>
          <p className="mt-4 font-mono text-[12px] tracking-[1px] uppercase text-ink-faint">
            {KOFI_LABEL}
          </p>
        </section>

        <section className="border-t border-divider pt-8">
          <p className="font-mono text-[12px] tracking-[1.5px] uppercase text-accent mb-3">
            transparencia
          </p>
          <h3 className="font-serif text-xl text-ink mb-3">
            ¿En qué se gasta el dinero?
          </h3>
          <ul className="font-serif italic text-ink-dim leading-relaxed list-disc list-inside space-y-1">
            <li>Servidor Hetzner Cloud (~7€/mes).</li>
            <li>Dominio y CDN Cloudflare (~10€/año).</li>
            <li>API de OpenAI para embeddings y reranking (~5-15€/mes según uso).</li>
            <li>Tiempo: investigar fuentes, escribir análisis, mantener el catálogo al día.</li>
          </ul>
          <p className="font-serif italic text-ink-dim leading-relaxed mt-4">
            Cuando los gastos están cubiertos, el resto se reinvierte en mejorar
            el cancionero · más fuentes, mejor búsqueda, más canciones
            analizadas con cariño.
          </p>
        </section>
      </main>
      <PublicFooter />
    </>
  );
}
