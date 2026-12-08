import KofiLink from "@/components/KofiLink";
import { KOFI_LABEL } from "@/lib/apoyo";

export default function ApoyoCTA({ ubicacion = "post" }: { ubicacion?: string }) {
  return (
    <section className="px-5 md:px-14 py-20 md:py-28 max-w-[920px] mx-auto text-center border-t border-b border-divider">
      <div className="flex items-center justify-center gap-3.5 mb-6">
        <span className="block w-6 h-px bg-accent" />
        <span className="font-mono text-[13px] tracking-[2px] uppercase text-accent">
          una invitación
        </span>
        <span className="block w-6 h-px bg-accent" />
      </div>

      <h2 className="font-serif text-3xl md:text-5xl text-ink leading-[1.1] tracking-[-0.5px] mb-6">
        Si te acompaña,{" "}
        <em className="text-accent">apóyalo</em>
      </h2>

      <p className="font-serif italic text-ink-dim text-lg md:text-xl leading-relaxed max-w-2xl mx-auto mb-10">
        Este es mi pequeño homenaje a Robe, siempre me sentiré en deuda
        eterna con él por todo lo que me ha dado. <em>Entre Interiores</em>{" "}
        se sostiene a base de embeddings e insomnio. Si este proyecto te
        dice algo, aunque sea un poquito, ayuda a que siga creciendo,
        verso a verso, teniendo en cuenta tu voz.
      </p>

      <KofiLink
        ubicacion={ubicacion}
        className="inline-block bg-accent hover:bg-accent-bright text-white font-mono text-[12px] tracking-[1.5px] uppercase px-9 py-4 transition-colors"
      >
        Invítame a algo pa podé fumar · Ko-fi →
      </KofiLink>

      <p className="mt-6 font-mono text-[12px] tracking-[1px] uppercase text-ink-faint">
        {KOFI_LABEL}
      </p>
    </section>
  );
}
