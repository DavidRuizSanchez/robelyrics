import { redirect } from "next/navigation";
import { apiFetch } from "@/lib/api";
import type { AuthMe } from "@/lib/types";
import { AdminPage, Callout, Details, EmptyState, Section } from "@/components/admin/ui";
import AnadirUrl from "./AnadirUrl";
import CorpusRow, { type CorpusItem } from "./CorpusRow";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Corpus · Admin · Entre Interiores",
  robots: { index: false, follow: false },
};

type Ritmo = {
  gasto_mes_usd: number;
  presupuesto_mes_usd: number;
  minutos_whisper_mes: number;
  minutos_fuera_de_cola_mes?: number;
  whisper_sin_duracion?: number;
  hechos_semana: number;
  max_semana: number;
};

type Cola = {
  cuenta: Record<string, number>;
  filas: Record<string, CorpusItem[]>;
  ritmo?: Ritmo;
};

function Lista({ items, vacio }: { items: CorpusItem[]; vacio: string }) {
  if (items.length === 0) return <EmptyState>{vacio}</EmptyState>;
  return (
    <div className="space-y-3">
      {items.map((it) => (
        <CorpusRow key={it.id} item={it} />
      ))}
    </div>
  );
}

// Si la sección enseña menos filas de las que hay, se dice: el recuento es un
// COUNT en la BD y la lista tiene tope.
function cuantos(total: number, enseñados: number): string {
  return total > enseñados ? `${total} (se ven ${enseñados})` : String(total);
}

export default async function AdminCorpusPage() {
  let me: AuthMe;
  try {
    me = await apiFetch<AuthMe>("/auth/me");
  } catch {
    redirect("/login?from=/biblioteca/admin/corpus");
  }
  if (!me!.is_admin) redirect("/biblioteca");

  let cola: Cola = { cuenta: {}, filas: {} };
  try {
    cola = await apiFetch<Cola>("/admin/corpus/queue");
  } catch {
    // silencioso: la página muestra estado vacío
  }
  const f = (estado: string) => cola.filas[estado] ?? [];
  const n = (estado: string) => cola.cuenta[estado] ?? 0;

  return (
    <AdminPage
      title="Corpus"
      intro="Vídeos de YouTube que pueden entrar en el corpus. El sistema los busca, los clasifica por lo que se fía de ellos, y tú decides. Al aprobar uno, tu Mac lo transcribe y lo sube."
    >
      <Callout tone="info" title="Modo sombra">
        Por ahora nada entra solo: también lo que el sistema da por bueno (niveles A y B) espera tu
        clic. Cuando lleves dos semanas sin rechazar ningún A, se puede activar la entrada automática.
      </Callout>

      <Section
        title="Añadir a mano"
        help="Para lo que la búsqueda aún no ha visto (un estreno de esta tarde) o no puede ver (un pódcast)."
      >
        <AnadirUrl />
      </Section>

      <Section
        title="Por decidir"
        count={cuantos(n("detected"), f("detected").length)}
        help="Primero lo que más se fía el sistema (A, luego B, luego C). Abre el vídeo si dudas: el enlace va a YouTube."
      >
        <Lista items={f("detected")} vacio="Nada pendiente." />
      </Section>

      <Section
        title="Fallidos"
        count={cuantos(n("failed"), f("failed").length)}
        help="Tu Mac no pudo bajarlo o transcribirlo. Se reintentan solos hasta tres veces; aquí puedes forzarlo o descartarlo."
      >
        <Lista items={f("failed")} vacio="Ninguno." />
        {n("abandoned") > 0 && (
          <Details
            className="mt-4"
            summary={`No se pudieron transcribir (${cuantos(n("abandoned"), f("abandoned").length)})`}
          >
            <p className="mb-3 text-sm text-ink-faint">
              Reintentar no lo arregla: restricción de edad, casi sin habla, privado o borrado. Si algo
              cambia, «Reintentar» lo devuelve a la cola.
            </p>
            <Lista items={f("abandoned")} vacio="Ninguno." />
          </Details>
        )}
      </Section>

      <Section
        title="En marcha"
        count={n("approved") + n("processing")}
        help="Primero los subtítulos de YouTube, que son gratis; Whisper solo si no los hay (o para una voz de casa con subtítulos automáticos y menos de 20 min)."
      >
        {cola.ritmo && (
          <p className="mb-3 text-sm text-ink-dim">
            Esta semana han entrado{" "}
            <span className="text-ink">
              {cola.ritmo.hechos_semana} de {cola.ritmo.max_semana}
            </span>{" "}
            (lo que no cabe espera a la siguiente). Whisper este mes:{" "}
            <span className="text-ink">
              {cola.ritmo.gasto_mes_usd.toFixed(2)} $ de {cola.ritmo.presupuesto_mes_usd} $
            </span>{" "}
            ({cola.ritmo.minutos_whisper_mes} min
            {cola.ritmo.minutos_fuera_de_cola_mes
              ? `, de ellos ${cola.ritmo.minutos_fuera_de_cola_mes} en la Mac fuera de la cola`
              : ""}
            )
            {cola.ritmo.whisper_sin_duracion
              ? `; como mínimo: ${cola.ritmo.whisper_sin_duracion} sin duración apuntada`
              : ""}
            .
          </p>
        )}
        <Lista items={[...f("processing"), ...f("approved")]} vacio="Nada esperando a tu Mac." />
      </Section>

      <Section title="Últimos que entraron" count={n("done")} help="Si algo no debía entrar, «Retirar» lo saca del corpus y de la búsqueda.">
        <Lista items={f("done")} vacio="Todavía nada." />
      </Section>

      <Section title="Descartados y retirados" count={n("retired")} help="No vuelven a proponerse.">
        <Lista items={f("retired")} vacio="Ninguno." />
      </Section>
    </AdminPage>
  );
}
