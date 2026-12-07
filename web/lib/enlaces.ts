// Lo que se promociona en `/enlaces`, la página del enlace de la bio de Instagram.
// Se elige a mano: cambiarlo es editar esta lista y desplegar el web. El orden
// de la lista es el orden de la página. El título, el resumen y la imagen salen
// del propio contenido (registro de estudios o API del blog), nunca se copian
// aquí, para que no se queden viejos si el contenido cambia.

export type Destacado =
  | { tipo: "estudio"; slug: string }
  | { tipo: "post"; slug: string };

export const DESTACADOS: Destacado[] = [
  { tipo: "estudio", slug: "mapa-de-robe" },
  { tipo: "estudio", slug: "repertorio-en-directo-extremoduro-robe" },
  { tipo: "post", slug: "flores-amarillas-2027-tributo-a-robe-en-plasencia" },
];

// Lo que otros medios han publicado sobre Entre Interiores. Va al final de la
// página, en su propia sección. Aquí no hay de dónde sacar título ni resumen,
// así que van escritos a mano, sin copiar el titular del medio. Más reciente
// primero.
export type Externo = {
  url: string;
  medio: string;
  formato: string;
  titulo: string;
  nota: string;
};

export const EXTERNOS: Externo[] = [
  {
    url: "https://www.elperiodicoextremadura.com/caceres-local/2026/12/06/243-huellas-robe-primeros-acordes-137100795.html",
    medio: "El Periódico de Extremadura",
    formato: "Reportaje",
    titulo: "El homenaje, en El Periódico de Extremadura",
    nota: "Cómo nació el mapa: la cinta de la maqueta, los dieciséis momentos de Plasencia y los boletos que llegaron a la Casa Real",
  },
  {
    url: "https://metalcry.com/tras-las-huellas-de-robe-iniesta-un-mapa-interactivo-recorre-su-vida-y-su-legado-musical/",
    medio: "Metalcry",
    formato: "Artículo",
    titulo: "El mapa de Robe, en Metalcry",
    nota: "Los 76 momentos y los 243 lugares del homenaje, de Plasencia al otro lado del charco",
  },
  {
    url: "https://www.laganzua.net/entrevistas/entrevista-david-ruiz-entre-interiores-338",
    medio: "La Ganzúa",
    formato: "Entrevista",
    titulo: "La entrevista en La Ganzúa",
    nota: "Cómo conocí a Extremoduro, por qué nació Entre Interiores y los primeros conciertos en Plasencia",
  },
  {
    url: "https://www.elperiodicoextremadura.com/caceres-local/2026/10/18/caceres-segunda-provincia-espana-conciertos-135294649.html",
    medio: "El Periódico de Extremadura",
    formato: "Reportaje",
    titulo: "El mapa de conciertos, en El Periódico de Extremadura",
    nota: "El estudio de los conciertos de Extremoduro y Robe, con Cáceres como segunda provincia en actuaciones",
  },
];
