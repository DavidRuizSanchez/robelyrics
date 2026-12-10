import type { MetadataRoute } from "next";
import { apiFetch } from "@/lib/api";
import { ESTUDIOS } from "@/lib/estudios";

const SITE_URL = process.env.SITE_URL || "https://entreinteriores.com";

type PublicSitemapEntry = {
  url_path: string;
  last_modified: string;
  entity_type: string;
};

// Sitemap basado en seo_content.published. Solo se incluyen URLs cuyo
// artículo SEO está publicado · el resto no existe para crawlers (devuelve
// 404 desde la plantilla pública).
//
// Cacheado una hora (antes se generaba en cada petición: 620 ms). Por eso los
// fallos del API se lanzan en vez de tragarse: un sitemap parcial se quedaría
// guardado una hora; lanzando, Next sigue sirviendo el último completo.
export const revalidate = 3600;

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const now = new Date();

  // URLs estáticas indexables (no van por seo_content.published).
  const urls: MetadataRoute.Sitemap = [
    { url: `${SITE_URL}/`, lastModified: now, changeFrequency: "weekly", priority: 1.0 },
    { url: `${SITE_URL}/discografia`, lastModified: now, changeFrequency: "weekly", priority: 0.9 },
    // Una por artista: son las que responden a «discografía de Extremoduro»
    // (4.400 búsquedas/mes) y «discografía de Robe» (~710), con contenido propio.
    { url: `${SITE_URL}/discografia/extremoduro`, lastModified: now, changeFrequency: "weekly", priority: 0.9 },
    { url: `${SITE_URL}/discografia/robe`, lastModified: now, changeFrequency: "weekly", priority: 0.85 },
    { url: `${SITE_URL}/temas`, lastModified: now, changeFrequency: "weekly", priority: 0.85 },
    { url: `${SITE_URL}/lugares`, lastModified: now, changeFrequency: "weekly", priority: 0.85 },
    { url: `${SITE_URL}/conceptos`, lastModified: now, changeFrequency: "weekly", priority: 0.8 },
    { url: `${SITE_URL}/blog`, lastModified: now, changeFrequency: "weekly", priority: 0.85 },
    { url: `${SITE_URL}/personas`, lastModified: now, changeFrequency: "weekly", priority: 0.85 },
    { url: `${SITE_URL}/grupos`, lastModified: now, changeFrequency: "weekly", priority: 0.85 },
    { url: `${SITE_URL}/sellos`, lastModified: now, changeFrequency: "weekly", priority: 0.8 },
    { url: `${SITE_URL}/libros`, lastModified: now, changeFrequency: "weekly", priority: 0.8 },
    { url: `${SITE_URL}/estudios`, lastModified: now, changeFrequency: "monthly", priority: 0.8 },
    // Los estudios van uno a uno: son pocos, llevan su propia fecha y son la
    // pieza que se enlaza desde fuera, así que entran con prioridad alta.
    ...ESTUDIOS.map((e) => ({
      url: `${SITE_URL}/estudios/${e.slug}`,
      lastModified: new Date(e.dateModified),
      changeFrequency: "monthly" as const,
      priority: 0.9,
    })),
    { url: `${SITE_URL}/sobre`, lastModified: now, changeFrequency: "yearly", priority: 0.5 },
    { url: `${SITE_URL}/en-los-medios`, lastModified: now, changeFrequency: "weekly", priority: 0.5 },
    { url: `${SITE_URL}/buscar`, lastModified: now, changeFrequency: "monthly", priority: 0.5 },
    { url: `${SITE_URL}/legal/aviso`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/legal/privacidad`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/legal/cookies`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/legal/terminos`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/legal/takedown`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/legal/atribuciones`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
  ];

  // Detalles de taxonomías y posts publicados.
  {
    const [themes, places, concepts, posts, books] = await Promise.all([
      apiFetch<{ slug: string; song_count: number }[]>("/public/themes", { authenticated: false }),
      apiFetch<{ slug: string; song_count: number }[]>("/public/places", { authenticated: false }),
      apiFetch<{ slug: string; song_count: number }[]>("/public/concepts", { authenticated: false }),
      apiFetch<{ slug: string; published_at: string }[]>("/public/posts/sitemap", { authenticated: false }),
      apiFetch<{ slug: string }[]>("/public/books", { authenticated: false }),
    ]);
    for (const t of themes) {
      urls.push({ url: `${SITE_URL}/temas/${t.slug}`, lastModified: now, changeFrequency: "weekly", priority: 0.7 });
    }
    for (const p of places) {
      urls.push({ url: `${SITE_URL}/lugares/${p.slug}`, lastModified: now, changeFrequency: "weekly", priority: 0.7 });
    }
    for (const c of concepts) {
      urls.push({ url: `${SITE_URL}/conceptos/${c.slug}`, lastModified: now, changeFrequency: "weekly", priority: 0.7 });
    }
    for (const post of posts) {
      urls.push({
        url: `${SITE_URL}/blog/${post.slug}`,
        lastModified: new Date(post.published_at),
        changeFrequency: "monthly",
        priority: 0.65,
      });
    }
    for (const book of books) {
      urls.push({ url: `${SITE_URL}/libros/${book.slug}`, lastModified: now, changeFrequency: "monthly", priority: 0.7 });
    }
  }

  const entries = await apiFetch<PublicSitemapEntry[]>("/public/sitemap-entries", {
    authenticated: false,
  });

  const priorityFor = (kind: string) =>
    kind === "artist"
      ? 0.9
      : kind === "album"
      ? 0.8
      : kind === "person"
      ? 0.75
      : kind === "band"
      ? 0.75
      : 0.7;

  for (const e of entries) {
    urls.push({
      url: `${SITE_URL}${e.url_path}`,
      lastModified: new Date(e.last_modified),
      changeFrequency: "monthly",
      priority: priorityFor(e.entity_type),
    });
  }

  return urls;
}
