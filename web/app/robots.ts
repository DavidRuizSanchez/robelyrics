import type { MetadataRoute } from "next";

const SITE_URL = process.env.SITE_URL || "https://entreinteriores.com";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/"],
        // `/biblioteca/` y `/login` NO van aquí (08-12-2026). Con Disallow, Google no
        // podía leer su noindex y GSC tenía 87 fichas de canción de la biblioteca
        // «indexadas aunque bloqueadas por robots.txt»: las descubre por el enlace
        // «la biblioteca» de cada canción pública. Se rastrean y se excluyen con
        // `X-Robots-Tag: noindex` (middleware y next.config) y la metadata de /login.
        // Google: «Using a robots.txt rule is not recommended for blocking a page, and
        // will actually prevent noindex from being seen by Google.»
        disallow: [
          "/logout",
          // Estado de sesión que pide la cabecera desde el cliente: no es contenido.
          "/sesion",
          "/api/",
          "/*?_rsc=",
          // SERPs internas de búsqueda: thin content / duplicado del catálogo.
          // Bloqueamos las URLs con query (`/buscar?q=...`); el hub `/buscar`
          // sin query queda crawleable para la SearchAction de WebSite.
          "/buscar?",
        ],
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
