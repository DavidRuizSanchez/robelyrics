"""Logs de acceso de Caddy: parseo, clasificación de agentes, ingesta y resúmenes.

Petición de David (02-12-2026): saber quién visita la web (buscadores, IA que
entrena, IA que busca, agentes y visitas lanzadas desde asistentes, personas) para
sacar ideas de posicionamiento y de visibilidad en IA.

  - `parseo`: una línea JSON de Caddy → `Peticion`.
  - `recursos`: tipo de recurso, tipo de página y si llega desde un asistente de IA.
  - `clasificador`: quién es (registro `data/agentes.yaml` + señales de navegador).
  - `verificacion`: si de verdad es quien dice ser (rangos publicados, DNS inverso).
  - `ingesta` y `resumenes`: la parte de base de datos.

Lo puro va separado de la BD a propósito: los tests corren sin Postgres.
"""
