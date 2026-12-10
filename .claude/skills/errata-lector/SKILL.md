---
name: errata-lector
description: Resuelve una errata que un lector ha mandado desde el widget "¿Ves algo mal?" de entreinteriores.com, de punta a punta. La comprueba en fuentes online. Si se confirma, corrige la página directamente y manda un correo a David y otro al lector ("gracias, ya está corregido"). Si no se confirma, no toca nada, avisa a David y deja en Gmail un borrador para el lector ("gracias, no hemos podido verificarlo, ¿de dónde lo has sacado?"). Usar cuando David diga que ha llegado una errata, o cuando el digest "N errata(s) por revisar" traiga una con email.
type: workflow
---

# Skill: errata de un lector

Proceso fijado por David el 09-12-2026. Cada errata que llega con email pasa por aquí, entera.

**Herramienta:** `python3 -I api/scripts/errata/lector.py`, que corre en el host. Sin `--yes`, todo
es vista previa.

## Reglas que no se negocian
- **Nada se corrige sin fuente.** Hace falta una fuente primaria (créditos de un disco, web oficial o
  testimonio en primera persona) o dos fuentes independientes, consultadas en el momento.
  - El corpus y `data/reference/` sirven de apoyo; por sí solos no bastan.
  - Wikipedia cuenta como una fuente, no como dos aunque otra web la copie.
  - Si un medio bloquea la descarga (403/406), no se disfraza el cliente: se usa otra fuente o se lee
    con el navegador.
- **Lo confirmado se corrige sin preguntar** (autorización permanente de David). Se corrige en todos
  los sitios donde aparezca, aunque la página esté en enfriamiento (`cambios_recientes`): así se hizo
  con las erratas 54 y 55.
- **El "ya está corregido" solo sale de una errata `applied`**, y el script lo hace cumplir.
- **Al lector, si no se confirma, nunca se le escribe directamente**: solo se deja un borrador.
- Los emails y nombres de los lectores no van al repo, que es público.

## Pasos

### 1. Leer
`lector.py pendientes` lista las erratas abiertas con su texto, la página, el nombre, el email y la
fecha. `lector.py ver ID` enseña una sola.

### 2. Localizar la afirmación
Busca la frase exacta en:
- **La página servida**, con `curl` a `https://entreinteriores.com/<ruta>`.
- **La BD de prod**, por `ssh robelyrics` + `docker exec robelyrics-api`:
  - `seo_content` (`body_md`, `meta_title`, `meta_description`, `h1`);
  - los campos de la entidad (`persons.stage_name`/`full_name`, que no tienen `name`, y
    `band_memberships`, fechas, créditos);
  - `posts` publicados, por si repiten lo mismo;
  - el JSON-LD sale de esos campos al servir.
- **Otras páginas con el mismo dato**: un `ILIKE` sobre `seo_content.body_md` y `posts.body_md`.

### 3. Verificar
Registra cada afirmación comprobada (A-01, A-02…) con:
- cita literal;
- URL;
- fecha de consulta;
- lo que confirma o contradice.

Veredicto:
- **CONFIRMADA**: lo que dice el lector es cierto.
- **PARCIAL**: es cierta una parte.
- **REFUTADA**: las fuentes dicen lo contrario.
- **NO VERIFICABLE**: no hay fuentes suficientes ni a favor ni en contra.

Pistas que ya han funcionado:
- `es.wikipedia.org/w/index.php?title=X&action=raw`, buscando la sección "Personal" o "Créditos".
- MusicBrainz `ws/2` con `inc=artist-rels`.
- Los subtítulos de una entrevista en YouTube:
  `api/.venv/bin/yt-dlp --skip-download --write-auto-subs --sub-langs es`. Son automáticos y vienen
  con erratas: sirven para comprobar el sentido, no para citar palabra por palabra.

### 4a. CONFIRMADA
1. **Corrige el mínimo texto** en todos los sitios del paso 2.
   - **Ficha (`seo_content`)**: primero `ContentRevision(target_kind="seo_content", …,
     reason="errata #ID")` con la página entera, luego el cambio y `commit`. Por último
     `app.services.publishing.revalidate_paths([ruta])`. Patrón en `api/scripts/seo/quitar_rayas.py`.
     Nunca vacíes la caché entera.
   - **Post**: `api/scripts/blog/corregir_post.py`, en simulacro y luego con `--apply`. Sin nota
     visible y con la fecha de siempre.
   - **Campos de entidad** (nombre real, fechas, miembros): se corrigen en su tabla, porque de ahí sale
     el JSON-LD.
   - Si toca title, description o H1: solo se corrige el dato, no se reescribe.
2. Comprueba la página servida con `curl`: el dato nuevo está y el viejo ya no.
3. `lector.py cerrar ID --estado applied --nota "<qué se cambió y dónde · fuentes>" --yes`.
4. `lector.py agradecer ID --texto gracias.txt --yes`: correo al lector desde hola@ con copia a hola@.
5. `lector.py avisar-david ID --texto aviso.txt --yes`.

### 4b. PARCIAL
- Se corrige solo lo confirmado (como en 4a) y la errata se cierra `applied`.
- Al lector se le deja un borrador con `borrador ID --parcial`, explicando qué se ha corregido y
  pidiendo la fuente del resto.
- David recibe el aviso.

### 4c. REFUTADA o NO VERIFICABLE
1. No se toca nada.
2. `lector.py cerrar ID --estado rejected --nota "sin verificar: <fuentes> · pedida la fuente al
   lector el dd-mm" --yes`. Si el lector contesta con una fuente, se reabre y se repite el proceso.
3. `lector.py avisar-david ID --texto aviso.txt --yes`.
4. `lector.py borrador ID --texto borrador.txt --yes`: queda en Gmail, sin enviar.

### Errata sin email
Solo se avisa a David.

## Los textos

**Aviso a David** (texto plano):
- qué escribió el lector, en qué página y cuándo;
- el veredicto;
- las afirmaciones A-nn con su cita y URL;
- si se corrigió, el antes y el después de cada sitio tocado, más la nota de cierre;
- si no se corrigió, qué dice el borrador.

**Al lector:**
- La voz de David: cercana, breve y en primera persona del plural.
- Firma: "David · Entre Interiores".
- Saludo con su nombre si lo dio.
- Comillas rectas, "Robe" (nunca "Robe Iniesta") y nada que no esté en las fuentes.
- Sin teléfono, sin ofrecer entrevista y sin enlaces de seguimiento.
- **Corregida**: gracias, qué se ha cambiado y el enlace a la página.
- **No verificada**: gracias, "no hemos podido verificarlo", y si se ha refutado, una línea con lo que
  dicen nuestras fuentes. Después, "¿nos dices de dónde lo has sacado?", por si se nos escapa algo.

Deja los tres textos en el scratchpad de la sesión, nunca en el repo.
