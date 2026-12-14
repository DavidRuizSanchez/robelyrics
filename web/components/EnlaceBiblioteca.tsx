"use client";

import Link from "next/link";
import ForSession from "@/components/ForSession";

// Un enlace público hacia la biblioteca, que sin sesión lleva a /registro.
//
// La biblioteca es privada y está en el Disallow del robots.txt. Con
// `rel="nofollow"` no bastaba: el 08-12-2026 Google tenía 87 fichas de
// /biblioteca «indexadas aunque bloqueadas por robots.txt», descubiertas por el
// enlace «la biblioteca» de cada canción, que ya era nofollow (para Google es
// una pista, no un bloqueo). Lo que corta eso es que lo servido no lleve
// ninguna URL de /biblioteca:
//   - `ForSession` pinta en el servidor la variante anónima (/registro), que es
//     la que ve Googlebot, y cambia a la de socio al hidratar.
//   - La ruta llega SIN el prefijo y se compone aquí, en el cliente. Si llegara
//     entera, iría escrita en el payload de React de la página aunque el
//     `<a>` no se pinte.
// Para un anónimo es además el sitio útil: /biblioteca le mandaba al login.
const PREFIJO = "/biblioteca";

export default function EnlaceBiblioteca({
  ruta,
  children,
  paraSocio,
  className,
  title,
  cursor = true,
}: {
  // La ruta DENTRO de la biblioteca: "/consultorio", "?mode=semantic#search",
  // "/extremoduro/agila/so-payaso".
  ruta: string;
  children: React.ReactNode;
  // Otro texto para quien ya tiene cuenta («entrar a tu biblioteca» frente a
  // «crear cuenta gratis»). Por defecto, el mismo.
  paraSocio?: React.ReactNode;
  className?: string;
  title?: string;
  cursor?: boolean;
}) {
  const extra = cursor ? { "data-cursor": "hover" } : {};
  return (
    <ForSession
      anon={
        <Link href="/registro" className={className} title={title} {...extra}>
          {children}
        </Link>
      }
      member={
        <Link href={PREFIJO + ruta} rel="nofollow" className={className} title={title} {...extra}>
          {paraSocio ?? children}
        </Link>
      }
    />
  );
}
