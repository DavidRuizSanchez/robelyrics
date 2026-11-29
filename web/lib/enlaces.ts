// Lo que se promociona en `/enlaces`, la página del enlace de la bio de Instagram.
// Se elige a mano: cambiarlo es editar esta lista y desplegar el web. El orden
// de la lista es el orden de la página. El título, el resumen y la imagen salen
// del propio contenido (registro de estudios o API del blog), nunca se copian
// aquí, para que no se queden viejos si el contenido cambia. La excepción es lo
// externo (una entrevista en otro medio): no hay de dónde sacarlo, así que su
// texto va escrito aquí y abre en otra pestaña.

export type Destacado =
  | { tipo: "estudio"; slug: string }
  | { tipo: "post"; slug: string }
  | {
      tipo: "externo";
      url: string;
      etiqueta: string;
      titulo: string;
      resumen: string;
      medio: string;
    };

export const DESTACADOS: Destacado[] = [
  {
    tipo: "externo",
    url: "https://www.laganzua.net/entrevistas/entrevista-david-ruiz-entre-interiores-338",
    etiqueta: "Entrevista",
    titulo: "La entrevista en La Ganzúa",
    resumen:
      "Cómo conocí a Extremoduro, por qué nació Entre Interiores y los primeros conciertos en Plasencia, contado en la revista La Ganzúa.",
    medio: "La Ganzúa",
  },
  { tipo: "estudio", slug: "repertorio-en-directo-extremoduro-robe" },
  { tipo: "post", slug: "flores-amarillas-2027-tributo-a-robe-en-plasencia" },
];
