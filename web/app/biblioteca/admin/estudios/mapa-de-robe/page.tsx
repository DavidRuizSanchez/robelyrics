import { redirect } from "next/navigation";
import { apiFetch } from "@/lib/api";
import type { AuthMe } from "@/lib/types";
import MapaRobe from "@/components/estudio/mapa-robe/MapaRobe";
import type { Datos } from "@/components/estudio/mapa-robe/montar";
import datos from "@/components/estudio/mapa-robe/datos-mapa-robe.json";

// Vista previa PRIVADA de «El mapa de Robe» hasta el lanzamiento (cerca del 10-12-2026).
//
// El middleware solo comprueba que haya cookie de sesión y cualquiera puede registrarse, así que
// el control de admin lo hace esta página, como el resto del panel. No está en el registro de
// estudios (`lib/estudios.ts`): ni /estudios, ni sitemap, ni newsletter la conocen. Lanzar es
// darla de alta allí (y en `api/app/services/estudios.py`) y engancharla en /estudios/[slug].
export const dynamic = "force-dynamic";

export const metadata = {
  title: "El mapa de Robe (vista previa) · Admin · Entre Interiores",
  robots: { index: false, follow: false },
};

export default async function VistaPreviaMapaRobe() {
  let me: AuthMe;
  try {
    me = await apiFetch<AuthMe>("/auth/me");
  } catch {
    redirect("/login?from=/biblioteca/admin/estudios/mapa-de-robe");
  }
  if (!me!.is_admin) redirect("/biblioteca");

  return (
    <>
      <div className="px-5 md:px-14 max-w-[1100px] mx-auto pt-4 pb-2 text-[13px] text-[#c4b8a0]">
        Vista previa privada · no está publicada ni enlazada en ningún sitio.
      </div>
      <MapaRobe datos={datos as unknown as Datos} />
    </>
  );
}
