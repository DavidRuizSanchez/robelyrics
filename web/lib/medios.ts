// Lo que otros medios han publicado o emitido sobre Entre Interiores. Es la única
// lista del web: de aquí salen la página /en-los-medios (todas), la sección de
// /enlaces (solo las de `enBio`, que elige David) y la de /prensa/mapa-de-robe.
//
// La newsletter tiene su propia lista en `api/app/services/en_los_medios.py`,
// porque el web y el api no se ven: al añadir una pieza que deba ir al correo,
// hay que tocar las dos.
//
// Título y nota se escriben a mano después de leer la pieza entera: nunca el
// titular del medio. Más reciente primero.
export type Aparicion = {
  url: string;
  medio: string;
  programa?: string;
  fecha: string; // ISO, la de publicación o emisión
  formato: string;
  titulo: string;
  nota: string;
  // Dónde empieza lo nuestro dentro de un audio o vídeo largo.
  minuto?: string;
  // Si la pieza enlaza a la web (comprobado leyéndola).
  enlaza: boolean;
  enBio: boolean;
};

export const APARICIONES: Aparicion[] = [
  {
    url: "https://cadenaser.com/audio/ser_extremadura2_hoyporhoyextremadura_20261210_122000_130000/",
    medio: "Cadena SER",
    programa: "Hoy por Hoy Extremadura",
    fecha: "2026-12-10",
    formato: "Entrevista en la radio",
    titulo: "La entrevista en la SER",
    nota: "El día del primer aniversario: cómo nació el mapa de la vida de Robe, el estudio de sus conciertos y lo que viene",
    minuto: "12:30",
    enlaza: false,
    enBio: false,
  },
  {
    url: "https://metalcry.com/entrevista-a-david-ruiz-entre-interiores-robe-tenia-esa-cualidad-de-describir-sentimientos-que-llevas-dentro-y-crees-que-son-solo-tuyos/",
    medio: "Metalcry",
    fecha: "2026-12-10",
    formato: "Entrevista",
    titulo: "La entrevista en Metalcry",
    nota: "Once respuestas sobre Robe, la web y el mapa de su vida",
    enlaza: true,
    enBio: false,
  },
  {
    url: "https://www.telecinco.es/famosos/20261210/robe-primer-aniversario-muerte-fans-homenaje-mapa-vida-ano-triste_18_020923273.html",
    medio: "Telecinco",
    fecha: "2026-12-10",
    formato: "Reportaje",
    titulo: "El mapa de Robe, en Telecinco",
    nota: "El mapa de su vida en el primer aniversario, con el bar Simetría de Plasencia y sus primeras clases de guitarra",
    enlaza: true,
    enBio: false,
  },
  {
    url: "https://www.telecinco.es/noticias/cultura/20261210/robe-iniesta-santuario-palencia-fans-siguen-rindiendo-tributo-upp3rs_18_020927840.html",
    medio: "Telecinco",
    fecha: "2026-12-10",
    formato: "Mención",
    titulo: "El santuario de Palencia, en Telecinco",
    nota: "Un reportaje sobre el santuario de Palencia donde sus fans le rinden tributo, que cita el mapa de la web",
    enlaza: true,
    enBio: false,
  },
  {
    url: "https://www.diariodemallorca.es/cultura/2026/12/10/aniversario-muerte-lider-extremoduro-robe-137331216.html",
    medio: "Diario de Mallorca",
    fecha: "2026-12-10",
    formato: "Reportaje",
    titulo: "La huella de Robe en Mallorca",
    nota: "Sus conciertos en la isla, desde El Barco de Palma en 1992, con el mapa y la web citados",
    enlaza: false,
    enBio: false,
  },
  {
    url: "https://www.elperiodicoextremadura.com/caceres-local/2026/12/06/243-huellas-robe-primeros-acordes-137100795.html",
    medio: "El Periódico de Extremadura",
    fecha: "2026-12-06",
    formato: "Reportaje",
    titulo: "El homenaje, en El Periódico de Extremadura",
    nota: "Cómo nació el mapa: la cinta de la maqueta, los dieciséis momentos de Plasencia y los boletos que llegaron a la Casa Real",
    enlaza: true,
    enBio: true,
  },
  {
    url: "https://metalcry.com/tras-las-huellas-de-robe-iniesta-un-mapa-interactivo-recorre-su-vida-y-su-legado-musical/",
    medio: "Metalcry",
    fecha: "2026-12-02",
    formato: "Artículo",
    titulo: "El mapa de Robe, en Metalcry",
    nota: "Los 76 momentos y los 244 lugares del homenaje, de Plasencia al otro lado del charco",
    enlaza: true,
    enBio: true,
  },
  {
    url: "https://www.laganzua.net/noticias/32961-extremoduro-y-robe-iniesta-analizados-por-david-ruiz-de-entre-interiores-este-proyecto-es-un-homenaje",
    medio: "La Ganzúa",
    fecha: "2026-11-29",
    formato: "Noticia",
    titulo: "La noticia en La Ganzúa",
    nota: "El resumen de la entrevista: un proyecto que es un homenaje y las canciones más tocadas en directo",
    enlaza: false,
    enBio: false,
  },
  {
    url: "https://www.laganzua.net/entrevistas/entrevista-david-ruiz-entre-interiores-338",
    medio: "La Ganzúa",
    fecha: "2026-11-29",
    formato: "Entrevista",
    titulo: "La entrevista en La Ganzúa",
    nota: "Cómo conocí a Extremoduro, por qué nació Entre Interiores y los primeros conciertos en Plasencia",
    enlaza: true,
    enBio: true,
  },
  {
    url: "https://www.elperiodicoextremadura.com/caceres-local/2026/10/18/caceres-segunda-provincia-espana-conciertos-135294649.html",
    medio: "El Periódico de Extremadura",
    fecha: "2026-10-18",
    formato: "Reportaje",
    titulo: "El mapa de conciertos, en El Periódico de Extremadura",
    nota: "El estudio de los conciertos de Extremoduro y Robe, con Cáceres como segunda provincia en actuaciones",
    enlaza: true,
    enBio: true,
  },
];

export function fechaLarga(iso: string): string {
  return new Date(`${iso}T12:00:00Z`).toLocaleDateString("es-ES", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Europe/Madrid",
  });
}
