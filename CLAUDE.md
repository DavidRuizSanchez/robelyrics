# RobeLyrics — Guía rápida para futuros agentes

Buscador semántico personal del universo **Extremoduro** y **Robe**. Stack: FastAPI + Postgres + Qdrant + Next.js 15. Uso privado con auth.

## Estética del frontend ("Entre Interiores")

- **Paleta**: granate `#a83a3a` sobre fondo deep-black `#0d0b0a`. Texto `#ede4d3` (papel). Acentos con divisores `rgba(237,228,211,0.08)`.
- **Tipografía**: serif **Cormorant Garamond** para titulares y letras (cuerpo grande, itálica para versos), mono **JetBrains Mono** para etiquetas y badges (10-13px, letterspacing 2-4px, uppercase), hand **Caveat** ornamental.
- **Tono**: editorial nocturno, minimalista, "guiños sin copiar marcas" — el logo "Sol & Nube" y el delfín ornamental son referencias al tatuaje de Robe pero no calcan ninguna marca registrada.
- **Cursor**: InkCursor granate personalizado en desktop (`pointer: fine`); el cursor real se oculta vía `cursor: none` global. El InkCursor se agranda al pasar sobre links/botones (`[data-cursor=hover]`).

## Estructura del repo

```
api/        FastAPI + scripts (ingesta, research, embeddings, distill, match_*)
web/        Next.js 15 (App Router) + Tailwind
data/       discography.yaml + sources.yaml (semilla)
docker-compose.yml (4 servicios)
```

## Cómo arrancar

```bash
cp .env.example .env  # rellenar OPENAI_API_KEY, GENIUS_TOKEN, JWT_SECRET, ADMIN_*, YOUTUBE_API_KEY
docker compose up -d --build
docker compose exec api alembic upgrade head
docker compose exec api python -m scripts.seed_admin
docker compose exec api python -m scripts.seed_catalog
# Para repoblar todo:
# docker compose exec api python -m scripts.ingest          (letras desde Genius)
# docker compose exec api python -m scripts.embed_lyrics    (vectoriza líneas+chunks)
# docker compose exec api python -m scripts.research.fetch_*  (fan content)
# docker compose exec api python -m scripts.research.link_sources_to_songs
# docker compose exec api python -m scripts.research.distill --only-missing
# docker compose exec api python -m scripts.research.vectorize_consensus
# docker compose exec api python -m scripts.research.update_interpretations_payload
# docker compose exec api python -m scripts.match_youtube
# docker compose exec api python -m scripts.match_lrclib
# docker compose exec api python -m scripts.news.aggregate           (27 fuentes → news_items)
# docker compose exec api python -m scripts.instagram.prepare_daily  (selecciona temas y prepara IG)
# docker compose exec api python -m scripts.instagram.publish_next   (publica el siguiente post)
# docker compose exec api python -m scripts.instagram.seed_video_assets  (catálogo de vídeo elegible)
# docker compose exec api python -m scripts.instagram.buscar_conciertos  (cataloga directos de YouTube)
# python -m scripts.instagram.transcribir_concierto --id X   (LOCAL: audio + Whisper)
# docker compose exec api python -m scripts.instagram.propose_clips      (propone clips; NO publica)
# docker compose exec api python -m scripts.instagram.notify_clips       (correo con los clips montados)
# python -m scripts.research.backfill_segments             (tiempos de las transcripciones; LOCAL)
# docker compose exec api python -m scripts.graph.embed_entity_bios  (vectoriza bio_long → entities_v1)
# docker compose exec api python -m scripts.seo.embed_pages          (resumen de cada página → pages_v1)
# docker compose exec api python -m scripts.blog.placement_backfill --dry-run  (¿ampliar o post nuevo?)
# docker compose exec api python -m scripts.blog.excluir_descargas --dry-run  (tacha keywords de descarga)
# docker compose exec api python -m scripts.seo.monitor_cambios --dry-run --limit 20  (monitor de cambios)
# docker compose exec -T api python -m scripts.audio.exportar_canciones > canciones_audio.json
# python -m scripts.audio.medir_canciones --canciones … --salida …   (LOCAL: audio de estudio)
# docker compose exec api python -m scripts.audio.importar_medidas --medidas /tmp/m.json  (en seco; --aplicar)
# docker compose exec api python -m scripts.graph.build_graph        (SIEMPRE el ÚLTIMO: reconstruye entity_edges)
```

El **knowledge graph** (`entity_edges`) conecta todas las entidades y alimenta el
motor de contenido (`deep_research.gather_entity_dossier` tira de él para que cada
página cite/relacione/complemente). Es VIVO: `build_graph` es idempotente y un cron
nocturno (03:30 UTC) re-vectoriza + reconstruye el grafo. **Tras cualquier seed o
ingesta que añada entidades/relaciones, correr `python -m scripts.graph.build_graph`.**
Extraer cualquier subgrafo: `scripts.graph.render_subgraph --entity <tipo>/<slug>` o
`GET /admin/graph/<tipo>/<slug>`. Afinidades/datos fuera de corpus se verifican en
Wikipedia/Google (`app/services/web_verify.py`) antes de afirmarse.

Puertos: postgres `5435`, qdrant `6333/6334`, api `8001`, web `3001`.

## Imágenes: ni rotas ni de otro

Dos fallos que volvían una y otra vez, con su causa raíz:

- **Rotas**: las fotos se guardaban como hot-link a `upload.wikimedia.org`, que
  responde **429** cuando el optimizador de Next pide varias desde la IP del server.
  Se rompían unas u otras según el momento. Existía un `--rehost` manual, pero el
  camino de asignación seguía guardando hotlinks: el problema regresaba solo.
- **Falsas**: se buscaban por nombre y se asignaban sin comprobar nada. Se colaron
  tocino ucraniano como «Salo», Fito Páez como Fito Cabrales, un homónimo mexicano y
  una foto de prensa sin fuente como «Rebrote».

`app/services/image_guard.py` es la guarda: **una URL externa nunca llega a la BD**
(`must_rehost` → se re-aloja en Cloudinary antes de guardar) y una foto solo se
publica si su PROCEDENCIA acredita a quién retrata (`verify_provenance` contra las
categorías de Commons, no contra el nombre del fichero). Estados: `accredited`,
`own_art` (arte IA propio: no afirma identidad), `legacy_cc` (re-alojada con autor y
licencia), `unaccredited`, `unverifiable`, `homonym_risk`.

**Ninguna imagen se borra automáticamente.** Los metadatos de Commons son irregulares
(a Leiva lo escriben «Leyva») y un falso positivo borraría contenido bueno de una web
pública. `scripts/seo/audit_images.py --fix --review` (cron 04:40 UTC) re-aloja lo
hotlinkeado y abre errata por cada foto dudosa; el borrado lo ejecuta una persona con
el botón «Arreglar» del panel de erratas.

Al tocar esto, ojo: **`Person` no tiene campo `name`** (es `stage_name` / `full_name`),
y leerlo mal dejaba el nombre vacío marcando como falsas TODAS las fotos de personas.

El arte por IA sale de `imaging._openai_background` (blog e Instagram tiran de ahí) con
`imaging.image_model()`: `OPENAI_IMAGE_MODEL`, por defecto `gpt-image-2`. **`gpt-image-1`
dejó de generar el 24-10-2026** (400 «does not exist») aunque siga saliendo en
`models.list()`, y todo caía a pollinations en silencio.

## Erratas: se arreglan solas o no molestan

El circuito de erratas (`/biblioteca/admin/erratas`) tiene un botón **Arreglar**
(`POST /errata/admin/{id}/fix` → `app/services/errata_fix.py`) que vuelve a pasar el
Motor de Consenso por esa errata concreta con las fuentes de AHORA. Cierra sola lo ya
resuelto, aplica lo que el consenso respalde y, cuando no puede, dice por qué. Mismas
reglas que el barrido: nada se aplica sin corroboración externa.

Caso fuerte: si falta un disco entero (`catalog`), `app/services/catalog_ingest.py` lo
da de alta **de punta a punta** — MusicBrainz (T1) para título/año/tracklist, letras de
LRCLIB/letras.com, embeddings, enlazado de versiones — pero solo si pasa SEIS puertas
duras (score, título, artista, año, tracklist, y que la canción esté en él). Si falla
una, no se toca nada. **Nunca se inventa un tracklist ni una letra.**

Un disco nuevo deja 9 páginas enlazadas que darían 404 hasta tener ficha SEO (cada una
cuesta ~2 min de motor profundo), así que el alta lanza
`scripts.seo.fill_missing_content --album-slug X` desatendido y el cron (04:20 UTC)
repesca lo que falte con `--missing`.

El digest diario (`scripts/notify_review.py`, 09:15 UTC) primero intenta arreglar la
cola y solo después avisa; **solo manda correo si hay novedad** (firma de lo pendiente
en `notification_digests`, recordatorio cada 14 días). `verification_records.applied_at`
distingue lo aplicado de verdad de lo re-verificado: `checked_at` se re-sella cada
noche y por eso el correo repetía siempre las mismas "auto-correcciones".

**Una errata con email se resuelve entera con la skill `errata-lector`** (David, 09-12-2026):
se comprueba en fuentes online. Si se confirma, se corrige directamente y salen dos correos, uno a
David y otro al lector ("ya está corregido"). Si no, no se toca, se avisa a David y al lector se le
deja un BORRADOR en Gmail pidiéndole la fuente. Herramienta: `api/scripts/errata/lector.py` (host,
`--yes` para actuar). El "ya está corregido" solo sale de una errata `applied`.

## Alta manual de noticias: en segundo plano, y con el editor jefe delante

Pegar una URL en `/biblioteca/admin/blog` **no** genera nada en la petición: crea un
`UrlIngestJob` y responde 202 en ~0,2 s. El trabajo lo ejecuta el servidor
(`app/services/url_ingest.py`), así que sobrevive a cerrar la pestaña, y el panel
pregunta por él en `GET /admin/ingest-jobs`. Es obligatorio que sea así: el ciclo
completo mide **264,8 s** en prod y **Cloudflare corta a los 100 s** — en síncrono
solo se veía un `524`, nunca el resultado.

Dos cosas que hay que respetar al tocar esto:

- **Un medio puede bloquear la descarga** (el WAF de deia.eus responde 406 a todo lo
  que no sea un navegador, incluso en su `robots.txt`). No se disfraza el User-Agent:
  el formulario tiene «cuerpo del artículo» para pegar el texto a mano, y con eso el
  resto del pipeline corre igual.
- **El gate de rigor** (`editorial_review`) sí corre aquí, con un reintento de
  investigación reforzada (`research_and_write(boost=True)`) si rechaza. Potenciar es
  traer MÁS MATERIAL REAL, nunca aflojar el listón. Pero el gate es durísimo y falla
  a favor del rechazo, así que «forzar» es la válvula: guarda igual con el veredicto
  colgado. `scripts/blog/audit_published.py` **despublica** lo que el gate rechaza y
  por eso **no está en el crontab**; dejarlo así hasta calibrarlo.

El motor busca el corpus por el sujeto **y** por las entidades citadas
(`news_research.entity_dossiers`): buscar «Bar Umore Ona de Bilbao» daba 0 resultados
mientras «Calle Esperanza S/N» —la canción de la que iba la noticia— daba su letra,
sus créditos y su disco.

## El corpus: vectorizar no es servir

`interpretations_v1` tenía el 100% del corpus embebido y aun así **420 de las 731
fuentes eran irrecuperables**. La única lectura de esa colección
(`search_interpretations_for_song_ids`) devuelve `payload.song_ids` para boostear el
ranking, así que una fuente sin canción asociada tenía su hit descartado: 141
transcripciones de YouTube (≈2,6 M de caracteres) y las 110 anotaciones de Genius
—estas además excluidas del ILIKE de `fetch_sources_for_entity`— pagadas en OpenAI y
mudas. El consultorio, encima, no consultaba esa colección en absoluto.

`retrieval.search_interpretations_passages` es el camino que faltaba: recupera por
SIGNIFICADO y devuelve el pasaje. El texto no vive en Qdrant a propósito, pero el
payload guarda `chunk_index`, así que se rehidrata gratis releyendo `content_clean` y
volviendo a trocear con el mismo `chunk_text` del indexado. Lo consumen las fichas SEO
(`deep_research`, bloque 4b), el blog (`news_research.corpus_research`, segunda pasada
tras el ILIKE) y el consultorio.

**En el consultorio ese material entra como material AJENO** (`author_is_robe=False`,
etiquetado «ANÁLISIS DE UN TERCERO») y nunca como voz de Robe. Un análisis de Juancares
o de Tesônica no es algo que Robe dijera, y las transcripciones automáticas traen
erratas (Whisper escribe «Robben y Niesta»): sirven de fondo, no como dato ni cita.

`scripts/audit_corpus.py` (cron 03:30, tras `audit_embeddings`) vigila que esto no
vuelva: cuenta por kind qué fuentes alcanza cada camino y lista las que no alcanza
ninguno. `audit_embeddings` cuenta puntos; este dice si sirven.

**Los libros entran íntegros, por secciones** (`scripts/research/import_book.py`,
09-12-2026). Hasta ese día las fuentes `libro` eran resúmenes de la web, y no había
una frase literal de ningún libro. `kind="book"` es una fuente por sección (h2/h3,
partida a 8.000 caracteres), vinculada solo a las canciones que el libro cita entre
«», y es FONDO: no se nombra ni se cita. **El texto no entra en el repo** (es
público): el epub se copia al contenedor, se importa y se borra (`docker exec -u 0`:
el usuario del api no puede borrar lo que copia `docker cp`). Dentro: *De
profundis* (ed. 2013, 159 secciones) y *Talento innato* (Jesús Casañas, 2023, 116
secciones, biografía no oficial). **Desde el 12-12-2026 las dos se AFIRMAN** (David: «los
libros aportan contexto verificado»; `OBRAS_AUTORIZADAS`), sin nombrarse (`source_guard`
caza a Casañas y el título como obra, no «su talento innato»). Solo *De profundis* es la
autorizada (`es_biografia_autorizada`): en el consultorio la otra llega como «un libro
sobre tu vida». Cada pasaje lleva `QUIEN_HABLA_EN_UN_LIBRO`: lo entrecomillado y atribuido
a Robe es suyo, el resto lo cuenta el autor. Las **242 citas literales de Robe** de los dos
libros están además como `robe_quote` en `robe_voice_v1`, firmadas con su entrevista
original si el libro la da y si no solo «Robe» (el libro no se nombra).

**La novela de Robe es su voz, pero es ficción** (*El viaje íntimo de la locura*,
2009; `import_book --kind robe_prose`, 12-12-2026). Vive SOLO en `robe_voice_v1`
(`embed_robe_voice --kinds robe_prose`), nunca en `interpretations_v1`: los caminos que
escriben tratan lo de esa colección como «lo que dijo Robe» y lo afirmarían. Por eso
`search_robe_voice` la excluye salvo `novela="con"` (buscador «Como lo diría Robe», un
pasaje, firmado «Robe, en «El viaje íntimo de la locura» (2009)») o `"solo"` (fichas,
como bloque `[book …]` de fondo). El consultorio la recibe con la etiqueta de ficción
y como mucho 3 pasajes. Los lectores de fuentes por nombre y por canción
(`FUERA_DE_FICHAS`) y el vectorizado nocturno la saltan; **los caminos que escriben la
ven rotulada como FICCIÓN** (David, 12-12-2026: «acceso a todo el corpus»): fichas, blog
(`bloque_material` la pone en un bloque que empieza por FONDO, fuera del verificador),
noticias y giras. En el consultorio, *De profundis* llega como «tu biografía autorizada», no como
un tercero del que no fiarse.

**La biografía autorizada se AFIRMA** (11-12-2026, `corpus_for_queries.OBRAS_AUTORIZADAS`):
*De profundis* deja de ser un tercero que hay que corroborar. Lo que cuenta se escribe en
nuestra voz, en el blog y también en fichas, ampliaciones y fusiones (lleva la etiqueta
`[BIOGRAFÍA AUTORIZADA]`, que no es de fondo). Sigue sin nombrarse ni citarse, y lo vigila
`source_guard`. El juez de una canción o un disco ve sus pasajes (`pasajes_autorizados`),
elegidos por `referenced_song_ids` y nunca por el título en la prosa: «Salir» casa con
cualquier frase. Un libro en papel entra por OCR (`ocr_vision.swift` → `libro_a_texto.py`
→ `import_book --texto`).

**Un análisis de canción tiene material musical propio** (`song_facts`): quién toca en la
grabación, dónde y cuándo se grabó y quién la produjo (MusicBrainz por pista; si la pista
no tiene músicos, el personal del disco de Wikipedia, dicho como del disco), y la
estructura de su letra sincronizada (`lines.start_seconds`, de LRCLIB: estrofas, la que se
repite, cuándo entra la voz, tramos largos sin verso nuevo). Un hueco no dice qué suena:
nunca «un solo de guitarra». La duración va truncada, como en las tiendas (3:09, no 3:10:
el fact-check lo tumbaba).

**Y cómo suena, medido en su audio** (`song_audio_facts`, 17-12-2026). Las 8 canciones
medidas el 16-12 caían en el juez por «no dice cómo suena». YouTube bloquea al servidor,
así que se mide en la Mac y se guarda EN BRUTO (tempo, croma medio, intensidad en dB cada
0,5 s, y las referencias de songbpm y de las webs de acordes). Qué se afirma lo decide
`app/services/song_audio.py` al leer, así una regla se ajusta sin volver a medir:

- **Tonalidad** solo si la del audio coincide con TODAS las referencias independientes
  (acordesweb copia a lacuerda: la misma huella cuenta una vez). **Tempo** solo con ±3 %
  frente a songbpm (en la muestra, 2 de 5 fallaban en proporción 3:2).
- **Intensidad** solo lo que se mueve 6 dB o más, ligado a la letra: intro baja, tramo sin
  voz que destaca, subida con el verso que arranca ahí, final que se apaga. Si el último
  verso cae fuera del audio, la letra es de otra toma y no se liga nada. Nunca un
  instrumento. El redactor no escribe los dB. **El silencio digital de los bordes no es la
  canción** (18-12-2026): los audios de YouTube traen 1-4 s a −65/−80 dB (Standby, 36 s al
  final) y fabricaban subidas («Lucha contigo sube 27 dB hacia el 0:08») y finales que «se
  apagan». Se mide solo lo que suena (`sonando`, −50 dB), y una subida en la primera
  frontera de la ventana (el 0:08) no se da: no se puede fechar.
- Circuito: `exportar_canciones` (prod, JSON a stdout) → `medir_canciones` (Mac, venv
  aparte con `scripts/audio/requirements-mac.txt`) → `importar_medidas` (prod, en seco
  imprime la línea de cada canción; `--aplicar` escribe). Sin cookies: si YouTube pide
  iniciar sesión queda `bloqueado`, para tras 3 seguidos y se reintenta otro día. El
  importador no pisa una medida buena con un bloqueo ni importa la de otro vídeo.

## Un post de noticia no se escribe con el titular

El 17-09-2026 salió publicado un post sobre el Día de Extremadura con **fotos de
Pep Guardiola** y afirmando que «figuras del mundo del fútbol como Guardiola
reconocen la influencia de Robe». La noticia iba de **María Guardiola**,
presidenta de la Junta, y el artículo lo decía en su segunda frase. Nadie lo
había leído: el camino de IG no descargaba el artículo.

Las noticias tienen DOS caminos y el de Instagram era un atajo. El del blog pasa
por investigación real y cuatro gates bloqueantes; el de IG pasaba por **una
llamada a gpt-4o-mini** con el titular y 280 caracteres de RSS, a `temperature
0.7`. Ninguna guarda del repo tocaba un caption: ni `editorial_review`, ni
`lyric_guard`, ni `find_especulacion`, ni `web_verify`, ni `image_guard`. Solo
`fact_check` con `use_web=False` dentro de un `try/except: pass`.

Y **se lo ordenaba el motor**, como pasó con los titles SEO: el prompt pedía
«añade SIEMPRE contexto» con cuatro ejemplos musicales, y su cláusula de escape
solo saltaba con «un apellido o nombre común (p.ej. Pérez)». «Guardiola» no le
parece común a un modelo.

**Sin material no hay post.** `article_extract.fetch_article` dice además POR QUÉ
falla, para separar «el medio bloquea bots» (definitivo: la salida es pegar el
texto) de «se cayó la red». `topics._admisible` descarta con motivo y
`publisher.prepare` lanza `SinMaterial`, que cubre el alta manual del panel —
antes un bypass completo. Habrá días de 0 ó 1 noticia: **es lo correcto, no una
avería**.

**El cuerpo del artículo SÍ se persiste** (`news_items.body_*`), cambiando la
política anterior. Vive lo que vive esa tabla (`purge_old`, 7 días): es caché de
trabajo, no archivo, y **no se copia al snapshot de `instagram_queue`**, que es lo
que sobrevive. De un artículo ajeno ahí sigue quedando titular, enlace y extracto.

**El 84,4% de las URLs son de Google News y no redirigen.** `google_news_url`
las traduce con la llamada firmada que usa la propia web. Desde una IP europea
Google manda la primera visita a `consent.google.com` y la página vuelve sin
firma: por eso va la cookie `SOCS`, que es lo que Google deja puesto cuando
alguien responde al banner. **Esto solo se ve en producción**: en un portátil
funciona sin ella. Y destapó un bug viejo — `fetch_article_text` sobre esos
enlaces no «caía al snippet», devolvía el **texto del banner de cookies**, que
pasa de `MIN_CHARS`, así que el `or news.summary` de `scrape_news.py:264` nunca
saltaba y el motor del blog investigaba con la política de privacidad de Google
dentro.

**Quién es quién, antes de escribir** (`news_entities`): las entidades se extraen
del CUERPO, no del titular —«Guardiola» a secas no devuelve ninguna persona en
Wikidata; «María Guardiola» devuelve «política española» a la primera— y se
desambigua contra el **contexto literal de la noticia**, no contra un léxico de
oficios: ni el entrenador ni la presidenta son músicos, y el segundo candidato del
nombre completo es *otra política*, portuguesa. **Con dos candidatos vivos no hay
entidad.** El nombre corto se funde en el completo, o la regla dura silenciaría a
quien el propio artículo identifica.

REGLA DURA: lo que no se identifica no se nombra, no da foto y no da hashtag. Si
es el sujeto, no hay post. Y **se comprueba después, por texto** (`newsroom`), no
se le pide al modelo: es determinista, corre sin clave y es lo que habría parado
el incidente.

**La foto va por procedencia** (`identity_photo`): ficha propia → P18 de Wikidata
del QID resuelto contra Commons → Google con la consulta CONSTRUIDA desde la
entidad → arte propio. `photo_finder` se queda para evergreen y blog. En
`image_guard`, `expected_terms` caza el homónimo de mismo país y distinto oficio
(`_FOREIGN_HINTS` solo veía los de otro país) y es **opt-in**: sin él, el
veredicto es idéntico, porque esa función mueve el cron de las 04:40 y un
`homonym_risk` de más abriría erratas sobre fotos buenas.

En `identity_guard`, **sin foto de referencia se pregunta por CONTRADICCIÓN, no
por reconocimiento**. Un modelo no puede afirmar que una cara es la de una
diputada que no ha visto nunca, y preguntándoselo así dice que sí a todo; sí
puede ver un banquillo y un escudo del City.

**El gate del caption** (`caption_guard`) lo destapó todo: lo falso NO era la
relación —«Guardiola reconoce la influencia de Robe» se sostiene en el artículo,
que habla de un lema inspirado en él— sino el inciso «del mundo del fútbol», un
ATRIBUTO que contradice a la entidad identificada. Eso lo caza
`contradice_la_identidad`, frase a frase (un post de música puede nombrar un
estadio) y buscando también por el apellido: el artículo dice «María Guardiola» y
el caption decía «Guardiola», y sin eso el barrido daba «nada que revisar» justo
del post que había que cazar.

**Las relaciones se comprueban contra el ARTÍCULO, nunca contra la web.** Medido:
`verify_connection('Guardiola','Robe')` devolvía confirmado y su evidencia era la
propia noticia (confirma coaparición, no la relación); y `classify_fact('María
Guardiola es fan de Extremoduro')` volvía `supported` con la evidencia «fan
absoluto que soy de Extremoduro», que es una frase de OTRA persona. La ausencia
de evidencia BLOQUEA — al revés que en `classify_fact`, que existe para no BORRAR
datos de páginas ya publicadas; aquí vamos a AFIRMAR algo nuevo.

**El panel enseña de dónde sale cada cosa** (`instagram_post_evidence`): entidad
resuelta con su descripción y su QID, candidatos descartados, origen y veredicto
de la foto con la consulta literal y su página, y cada afirmación con su
evidencia. Antes decía `imagen ✓` —un booleano— sobre una foto de otra persona, y
la consulta solo quedaba en el log del cron, que rota. Un item `needs_human` **no
se lleva por delante un «aprobar todo»**: cada uno necesita su clic.

`scripts/instagram/audit_identidad.py` barre lo ya publicado. **No borra ni
despublica nada** (no hay camino para ello en el código, y no conviene que lo
haya: retirar un post es manual en instagram.com) y **no va al crontab** hasta
calibrarlo, misma decisión que `audit_published.py`.

## Una noticia del blog se escribe con su artículo

El 12-10-2026 salió «Flores Amarillas 2027» (post #65) con un cartel inventado:
Fito Cabrales «confirmado», Kutxi Romero y un tributo «Los Robe». Su artículo no
nombraba a ni un músico. El borrador era del 14-09, **antes** de `google_news_url`:
el modelo escribió con el titular y el banner de cookies. Y **se lo pedía el motor**:
el prompt quería «quién actúa… actuaciones» y el juez de rigor rechazaba un anuncio
sin lineup, así que rellenó con lo que el corpus sí trae (Kutxi y Fito hablando de
Robe). Ningún gate del blog miraba el artículo.

- **`app/services/source_grounding.py`**: todo nombre propio del cuerpo tiene que
  estar en el artículo, ser de casa (`nombres_de_casa`: catálogo y fichas) o estar en
  lo `propio` (el dossier de la BD). En una frase que ANUNCIA participación
  («actuará», «confirmado», «contará con», «cartel»…) solo vale el artículo: tener
  ficha no pone a nadie en un cartel. Una frase de participación sin nombres va al
  juez `caption_guard._lo_dice_el_articulo` (contra el artículo, nunca contra la
  web). Negar un anuncio («aún no se han anunciado los nombres») no se juzga: es lo
  que se le pide al redactor. Falla cerrado.
- **Dónde corre**: al final de `research_and_write` (después de `_polish`, que
  reescribe sin verificar) retira las frases; en `materialize_proposals` manda a
  revisión con `blocked_by="noticia"`. Las secciones de noticia se verifican contra
  lo afirmable (artículo + dossier), no contra la web y el corpus.
- **Sin artículo no hay post**: `scrape_news` ya no cae al resumen del RSS ni al
  titular, y el materializador descarta la noticia que no lo tiene (ni texto pegado).
- **La cola vieja se reescribe**: una noticia redactada antes de
  `NEWS_GROUNDING_SINCE` (23-09-2026) se vuelve a escribir con su artículo. Mismo
  patrón que «un post preparado no se entera de que has desplegado».
- **Fotos**: las webs de entradas (`blog_hero._OTRO_EVENTO_HOSTS`) no dan cabecera,
  porque su imagen es la portada de OTRO evento (el #65 llevaba una banda tributo de
  ticketere). `hero_guard` rechaza la foto cuyo texto visible la ata a otra banda,
  otro local u otro evento.
- Corregir lo publicado: `scripts/blog/corregir_post.py` (dry-run por defecto):
  pasa los gates contra las fuentes re-descargadas, guarda `content_revisions` y
  revalida. El `PUT /admin/posts` no hace ninguna de las tres cosas.

### Noticias por historias (`BLOG_NOTICIAS_HISTORIAS`, encendido en prod el 23-11-2026)

El motor de siempre hablaba del proceso ("la información disponible no identifica…") y
montaba secciones sobre lo que no sabía. `historias_disco.escribir_noticia` escribe la
noticia desde un inventario de historias con su tramo LITERAL del artículo. Medido el
20-11-2026 sobre noticias reales, montando los ficheros en prod sin desplegar:

- **La forma es la de las dos noticias que David aprobó a mano** (el sello y el cuadro):
  un cuerpo de dos o tres párrafos SIN encabezados, con cada dato una vez, y una sección
  de contexto. La primera versión escribía una sección por historia, como en un disco, y
  salían cinco apartados repitiendo el mismo premio: el juez las tumbaba con 22-42.
- **El redactor lee los párrafos de sus tramos** (`pasajes_de`), no el artículo entero.
  Lo que se comprueba se corta a 6.000 caracteres, y un artículo con la nota de prensa
  pegada pasa de 17.000: lo de más abajo se daba por "no dicho".
- **Solo se entrecomilla a Robe**, y solo si el artículo lo nombra al lado
  (`habla_robe`): en una entrevista a Uoho el editor marcó como de Robe una frase suya.
  Los títulos de obras ajenas salen literales del artículo y no cuentan como cita.
- **El año va en el pasaje que se comprueba.** Pedírselo al redactor no bastaba: el
  verificador se lo quitaba porque "el artículo no lo dice".
- **El contexto es material de casa** (`news_research.material_de_casa`): la lista de
  reconocimientos a Robe (`data/reconocimientos_robe.yaml`, curada por David, cada hecho
  con su fuente), las fichas de quien nombra el artículo, lo propio del dossier de sus
  canciones y el cuerpo de las noticias publicadas desde `NOTICIAS_FIABLES_DESDE`. Lo
  que repite la noticia no es contexto. El día D se vuelve a reunir igual.
- **Si la noticia es un homenaje a Robe, el contexto son los otros reconocimientos de la
  lista, tal cual** y sin pasar por el redactor (los adornaba y les cambiaba el orden).
  Si no lo es, el editor elige entre las fichas y lo publicado, y la lista ni la ve.
- **El juez mide una noticia que no es un concierto con vara de noticia breve**, y su
  suelo de palabras es 120. Antes solo conocía la crónica y el anuncio de un evento.

Sin historia del artículo no hay post.

### Lo que el juez ya tumbó no ocupa el calendario (01-12-2026)

En noviembre el blog no publicó 20 de 30 días, y el 01-12 llegó "Hoy no se publica" con
la efeméride de *Bienvenidos al temporal* dentro. No era mala suerte: de 17 programadas,
**11 estaban `retenida` desde que se prepararon**. Cada una se caía en 0,02 s el día que
le tocaba, la repesca gastaba sus tres intentos en otras retenidas (y en una noticia sin
artículo, que además se descartaba) y el auto-programador del panel las volvía a meter
en el calendario horas después.

- `publishing.sale_sola` / `fecha_atada` son la única regla. No sale sola lo `retenida`
  o `para_tu_lectura` sin `force_publish`.
- **La repesca** (`backfill_candidates`) no coge lo que no sale solo y prueba primero lo
  que ya `pasa`. Una noticia sin artículo se salta **sin gastar intento ni descartarse**.
  El correo dice qué le pasó a cada pieza (retenida y por qué, o descartada).
- **El auto-programador** no programa lo retenido. `juzgar_borrador` saca del calendario
  la atemporal que queda retenida al prepararla; una efeméride conserva su día.
- **`calendario_blog`** (`scripts/blog/revisar_calendario.py`, cron 07:00 UTC) mira los
  próximos 7 días: desprograma lo retenido y tapa su día con lo siguiente que `pasa`,
  manda a reescribir UNA vez la efeméride retenida (marca `reescrita_auto`, que
  `con_nota` conserva) y avisa con 3 días de margen de lo que necesita mano. Un correo
  por novedad (`notification_digests`, kind `blog_calendario`).

**Análisis de canción con su listón** (01-12-2026). Los cinco spotlights retenidos (34-58)
no tenían listón, ni búsqueda, ni la letra de su canción: el juez pedía versos y música y
el redactor respondía «la letra no aclara…». Criterio de David: **el listón no se toca; el
material musical se busca online**. `piece_checklist.LISTAS["song-analysis"]` (versos,
significado, música, origen, disco); los puntos con `web=` se buscan además con
`draft_generator._material_web` (Google + las 3 primeras páginas, sin webs de letras ni
vídeo) y entran como FONDO: solo se afirma lo que `corroborar` confirma. La letra de la
canción llega como `[LETRA]`, y «la letra no aclara/explica/identifica/dice» es una
confesión que `source_guard` quita. **Un «Cómo se hizo» se mide antes de proponerse**
(`catalog_ideas.historias_del_disco`, el mismo inventario del redactor): sin historias
afirmables bastantes no entra al banco.

**La canción de la semana mide su material musical** (`draft_generator.material_musical`,
mínimo 2 datos que NOMBREN la canción: de Robe o su entorno, o de la web corroborados).
Medido en prod: pasan 3 de 9 (So payaso, Jesucristo García, Standby). **Y aun así los
análisis están EN PAUSA** (`generate_proposals.SPOTLIGHTS_EN_PAUSA`, David, 01-12-2026):
«So payaso», con su material, sacó 38 en seco. El texto no llevaba ni un dato musical y
estaba lleno de cautelas. El fallo es del redactor, no del material: vuelven cuando se
rehaga «por historias», como los discos y las noticias.

**Método 3 del análisis de canción** (18-12-2026, listón de David: 6 de 8 en DOS tandas, ≥70
en los tres juicios). El redactor «por historias» no llegó (v1 0/8; v2 0-1 de 4 en cuatro
vueltas) y queda apagado tras `BLOG_CANCION_HISTORIAS`. Lo que sí llegó, con el redactor de
fichas: el juez lee la letra (`review(letra=)`; antes tumbaba lecturas que están en ella),
las guardas de canción también en ese redactor (`limpiar_cancion`: cuántas veces suena un
verso y qué pista es, contado; un «N veces» sin cita vale si lo respalda la estructura), y
**solo se proponen canciones con el sonido medido y ≥3 datos de la grabación**
(`song_facts.elegible_para_analisis`): sin sonido no hay de dónde sacar cómo suena sin
inventarlo. Se reescribe hasta 4 veces con objetivo interno 78 (`OBJETIVO_POR_TIPO`): el
piso de 70 no cambia, el margen es para la varianza del juez. Medido en seco: **7 de 8 en
las dos tandas**; los dos fallos, datos falsos bien cazados por el fact-check.

**Un patrón SQL no lleva «¿¡»** (`corpus_for_queries.patron_palabra`). Postgres aplica
`unaccent` también al patrón y convierte «¿» en «?»: con «¿Dónde están mis amigos?» salía
`\m?Donde…`, la consulta fallaba («quantifier operand invalid»), la transacción quedaba
abortada y el motor profundo caía entero sin decir por qué.

Medido el 23-11-2026 por el camino completo (`research_and_write` más los gates del día
D, en seco sobre 9 noticias reales). Lo que destapó:

- **El año de una fecha se sabe o no se pone** (`anios_de_fechas`): lo escribe el
  artículo, o lo fija su día de la semana entre el año anterior y el siguiente. Dar por
  hecho el año en curso fechó en 2026 el Flores Amarillas del 15 de mayo de 2027. Quien
  comprueba el texto contra el artículo recibe esas fechas (`nota_de_fechas`), o quita
  la frase que lleva el año.
- **El día D deja en paz el contexto**: el foco no corre sobre una noticia por historias
  (recortaba "Otros reconocimientos a Robe"), la comprobación contra el artículo recibe
  el material de casa entero, y el juez sabe que una sección final de contexto no es
  desvío.
- **El verbo que abre la frase no es parte del nombre** ("Participaron León y…").
- Sin arreglar, a sabiendas (David, 23-11-2026: "el sello lo dejamos como está"): el
  sello se queda en 113 palabras y cae por el suelo de 120; una entrevista y un anuncio
  de concierto sin contexto de casa no pasan el juez (se retienen).

Encendido ese mismo día con `BLOG_NOTICIAS_HISTORIAS=1` en el `.env` de prod. La variable
no llegaba al contenedor hasta añadir su línea en `docker-compose.yml` (mismo caso que
`CORPUS_AUTO_ENTRY`). Para apagarlo: vaciarla en el `.env` y recrear el api.

### Una noticia se juzga antes de su día (02-12-2026)

Ese día el blog no publicó, y en 45 días el juez había dejado pasar 4 de 26 piezas.
Las noticias no pasaban por `juzgar_borrador`: llegaban sin veredicto al día D y allí
las juzgaba UNA tirada, sin su artículo y sin reescritura. Lo retenido no volvía a
intentarse nunca. «El rey de la baraja» (#564) sacaba reject 58 tres de tres veces:
el criterio general de «desarrollo» mandaba sobre la vara de noticia breve.

- **El juez no mide la extensión de una noticia** (`editorial_review._criterio_desarrollo`,
  criterio de David): la pone el código (`MIN_WORDS_POR_TIPO["news"]`, 120). Tumba lo vago,
  lo que se deja datos que el ARTÍCULO trae, las fechas relativas («este viernes») y contar
  lo que la noticia no dice. El resto de piezas conserva su listón.
- **`noticia_prep.preparar_noticia`** la prepara con días de margen (cron de 5 min,
  `--noticias`). Lo creado antes del 24-11 se reescribe con el redactor por historias. Después
  pasa la cascada con el artículo, y su nota de fechas, delante. Si frena por estilo, se
  reescribe con los motivos del juez (`CORRECCIONES_NOTICIA`) hasta dos veces. El día D se
  fía del «pasa»; las guardas de verdad corren igual.
- **Un «pasa» sin juicio no se guarda nunca** (`blog_gates.JuezCaido`): sin clave o con el
  LLM caído, `review` deja pasar, y guardarlo haría que el día D no juzgara jamás.
- **Un fallo pasajero no descarta.** `google_news_url` recuerda lo ya resuelto: la #574 se
  descartó porque el mismo enlace se resolvió a las 08:01:05 y falló a las 08:01:06. Sin
  artículo por algo pasajero, la noticia se aplaza un día (`MAX_DIAS_SIN_ARTICULO`, 3).
- **Lo retenido se reescribe y, si no, llega con su botón**
  (`calendario_blog._retenidas_del_banco`). Se reescribe una vez con sus motivos, tres al
  día. Si sigue retenida por juez o foco, llega UNA vez con su texto y «Publicar tal cual»:
  la acción `force` del enlace de propuestas, que la programa en el primer día libre con
  `force_publish`. Con otro bloqueo no hay botón, porque no lo saltaría. Los spotlights
  siguen en pausa.

Medido en prod en seco antes de desplegar: la #564 pasó a 68 y 72. La del Pleno Infantil
(#567) no daba para el redactor y se arregló a mano con su artículo (92). Una noticia de
loas sin datos sigue cayendo (0-4).

## Apoyo: solo Ko-fi, en /apoyar

Desde el 02-12-2026 el único apoyo es Ko-fi (David: no hay recompensas que ofrecer;
Patreon fuera). Hasta ese día todos los «Apoyar» llevaban a `/biblioteca/donar`, que
exige sesión: quien no la tenía acababa en `/login`. Ahora `/apoyar` es pública (noindex)
y la URL vieja redirige desde `next.config.mjs`, porque el middleware corta antes. La URL
vive en `web/lib/apoyo.ts`. Cada clic se cuenta en GA4 (`apoyo_click`), y el texto es el
mismo que el panel de Ko-fi: «Invítame a algo pa podé fumar».

## El boletín cuenta lo que pasa en nuestro Instagram (17-12-2026)

Idea de David: una sección «esta semana en nuestro Instagram» con lo reseñable (que
Los Robe corrigieran un post y cómo se arregló, un comentario que se aclaró), contada
con transparencia y en tono de humor, con enlaces a los posts. **Las semanas sin nada
que contar no sale.**

- **La escribe Claude y la aprueba David.** `scripts.blog.ig_semana borrador --titulo …
  --fichero - [--guardar]` (en seco por defecto) la guarda en `newsletter_ig_semana`
  como `borrador` y le manda a David la vista previa exacta con Aprobar y Descartar
  (`/public/ig-semana-action`, token propio). Un borrador nuevo descarta los
  anteriores: lo que se aprueba es un texto concreto.
- Entra en el boletín del domingo lo aprobado en los últimos 8 días
  (`ig_semana.VENTANA_DIAS`), una vez por suscriptor, y dispara envío por sí sola.
- **El texto vive en la BD, nunca en el repo** (es público), y **lo privado no se
  cuenta**: ni se cita ni se parafrasea un mensaje directo. Los Robe, con el respeto de
  siempre: el humor va sobre nosotros, no a su costa.
- Enlaces solo a nuestro Instagram o a la web, `[texto](url)`. Sin raya larga y nunca
  «Robe Iniesta» (`ig_semana.problemas`). Antes de escribir, se releen los comentarios
  literales en la Graph API.

## Canales de YouTube: no todos son monotemáticos

Los canales que se barren viven en `data/sources.yaml` con `ingest: true`, y
`detect_uploads` itera todos (antes tenía `juancaraes` hardcodeado). La diferencia está
en `relevance`: `all` se lo traga todo (Juancares, que solo habla de esto) y `catalog`
pasa por `app/services/youtube_relevance.py`, que exige mención de Robe/Extremoduro o
de un título del catálogo — el vocabulario sale de la BD, así que un disco nuevo se
reconoce solo.

@tesonica es el caso: 134 uploads, de los que **39 van del universo Robe** (la serie
completa «LA LEY INNATA — Análisis exhaustivo», armonía y motivos conductores, que no
existe en ninguna otra fuente) y el resto es metal, chelo y vídeos personales.

Dos cosas medidas que conviene no deshacer:

- Los títulos de catálogo **cortos** («Mama», «Golfa», «La Carrera» → «carrera») solo
  casan como palabra completa y **solo en el título**, nunca en la descripción: buscar
  «carrera» en prosa larga metía un vídeo sobre Tarja Turunen que hablaba de «su
  carrera». El umbral está en 10 caracteres porque «La ley innata» normaliza a «ley
  innata», que son exactamente 10.
- El suelo de caracteres de una transcripción **escala con la duración**
  (`min_chars_for`). El valor fijo de 100 agotó los 3 intentos de un tráiler de
  Juancares por «transcripción demasiado corta», y casi la mitad de lo que entra de
  @tesonica son shorts de menos de 90 s.

El motivo del match viaja al email de aprobación: el filtro puede ser generoso porque
la decisión final es tuya, con el CTA de 1 click.

### La cola de ingesta y los rebuilds

Tres cosas que solo se ven cuando el api se reinicia mientras el daemon trabaja (o sea,
en cualquier deploy):

- **Un claim no expiraba.** Si el daemon muere entre `claim` y `complete`, o si recibe un
  502 porque el api está rebuildeando, el vídeo se quedaba en `processing`: `pending` no
  lo listaba y no había reintento posible. Ahora `pending` recoge los `processing` con
  más de `STALE_CLAIM_MINUTES` (30) sin tocar.
- **Un 409 por solape degradaba lo ya hecho.** El launchd dispara cada 15 min; si se
  cruza con una pasada manual, la segunda recibe 409 al reclamar lo que la primera ya
  terminó. Ese 409 se reportaba como fallo y el item quedaba `failed` **con su `done_at`
  sellado**, así que volvía a la cola y se re-pagaba Whisper. Cerrado por los dos lados:
  el daemon reconoce el 409 y `fail` no degrada un `done`.
- **Un 502 masivo no hace daño**, porque el `fail` también falla y no se quema ningún
  intento. Se vio en directo: 31 fallos seguidos durante un rebuild y los 30 vídeos
  siguieron en `approved` con `attempts = 0`.

**Lo que no tiene arreglo se aparta solo** (09-11-2026, `app/services/corpus_fallos.py`).
La pregunta no es «¿lo arregla reintentar?» sino «¿lo arregla algo que hagamos?»:
restricción de edad (pediría cookies, que no se usan), casi sin habla, privado o
borrado → al gastar el último intento pasa a **`abandoned`**, plegado en el panel con
su motivo y con «Reintentar». Un **extractor de yt-dlp roto** NO es permanente: no
gasta intento, queda marcado con la versión que falló y `pending?ytdlp=` lo omite
hasta que el daemon trae otra. Para todo esto `download_audio` sube a prod el
`ERROR:` real de yt-dlp; antes solo llegaba «exit status 1». Lo desconocido es
transitorio, a propósito: clasificar de más escondería algo.

iVoox (La Gran Travesía): **subir yt-dlp no lo arregla**, medido con 2026.8.19 y
2026.10.26. La página responde 502 y luego el extractor revienta. No se disfraza el
cliente; la salida es otra URL del mismo episodio o pegar el texto.

**Añadir a mano** desde `/biblioteca/admin/corpus` (`corpus_manual`): un YouTube
entra con su `video_id` real (`videos.list`, 1 unidad) y `detect_uploads` no lo
duplica. Entra `approved` con `descubierto_por="manual"`, sale el primero y **no
cuenta para el tope semanal**, pero sí respeta el presupuesto de Whisper.

El pipeline de noticias e Instagram vive en `app/services/instagram/` y se
gestiona desde `/biblioteca/admin/instagram`. Cron en
`infra/cron/production.crontab`. Guía de migración (jubilación del proyecto
local `entrenoticias/`) en `infra/MIGRATION_ENTRENOTICIAS.md`.

## Un post de Instagram que falla no puede evaporarse

Dos fallos que se destaparon juntos cuando el clip de la sala Vértigo, programado
para el 29-jul-2026 a las 20:30, sencillamente no salió:

- **Se re-subía lo que ya estaba subido.** Un clip de terceros lo baja el daemon
  de la Mac y va DIRECTO a Cloudinary: llega con `url` puesta y sin `local_path`,
  sin pisar el `/tmp` del servidor. `_media_lista` lo daba por bueno justamente
  por eso, pero el bucle de subida de `publish()` no hacía la misma comprobación
  y llamaba a `upload_video(None)` → «expected str, bytes or os.PathLike object,
  not NoneType». El comentario del propio bloque ya declaraba la intención
  correcta («si la publicación falla, reintentar no tiene que volver a subir
  nada»); solo faltaba el `if m.url: continue` que la cumpliera.
- **`failed` era terminal de hecho, no por decisión.** `next_pending` y
  `due_pinned` filtran por `pending`/`prepared`, así que un tropiezo transitorio
  borraba el post del calendario para siempre y en silencio. Ahora
  `instagram_queue.attempts` cuenta intentos y ambos selectores repescan lo
  `failed` mientras queden (`config.MAX_PUBLISH_ATTEMPTS`, 3).

Al marcar un fallo, ojo con **de quién es la culpa**: `_marcar_fallo(...,
quema_intento=False)` para lo global (la conexión con Meta caída), porque quemarle
intentos a un post por algo que no es suyo condena a la cola entera. Mismo criterio
que la cola de ingesta de YouTube con los 502 de un rebuild.

El test que existía no cazó nada de esto porque su mock de `upload_video` aceptaba
`None` tan campante: un mock más permisivo que la realidad no prueba el camino que
dice probar.

## Cuando Meta bloquea, la culpa no es del post

El 24-ago-2026 Instagram dejó de publicar y no se supo hasta el 4 de septiembre.
Meta había **restringido la cuenta** (`code 25 / subcode 2207050`, «User access is
restricted»): eso no lo arregla el código, se resuelve entrando a instagram.com
**desde el navegador** y confirmando lo que pida. La causa fue un inicio de
sesión desde una ubicación inusual (el titular, de vacaciones en Pontevedra) —
no el ritmo de publicación ni la API. Ante un 25/2207050, mirar eso primero
(ver `infra/META_RECONNECT.md`).

Lo que sí era nuestro es que un bloqueo reversible se llevara por delante 47 posts:

- **El health check daba verde falso.** `connection_is_healthy()` se apoya en un
  GET, y con la cuenta restringida las LECTURAS siguen funcionando —el IG Graph
  API no expone Account Quality por ningún endpoint—. Verificado en vivo durante
  el incidente: `debug_token` válido, perfil legible, cuota 0/100, vínculo
  Página↔IG intacto. Solo publicar estaba bloqueado. Por eso `puede_publicar` del
  panel NO sale de un GET, sino de los fallos recientes de la cola.
- **Se quemaba intento a ciegas.** `publisher` recibía el error de Meta ya
  serializado a texto por `_create_media`, así que no tenía con qué decidir. Ahora
  `graph_api` devuelve un `MetaError` con `code`/`subcode` y `errors.quema_intento`
  reparte: lo GLOBAL (cuenta, token, cuota, caída de Meta) no gasta intento; lo
  del ITEM (caption largo, aspect ratio, media no descargable) sí. **Un código
  desconocido SÍ gasta**, a propósito: no gastarlo dejaría la cola parada para
  siempre detrás del mismo item —`next_pending` ordena por `position` y reelige
  siempre el primero—, y ese es el fallo silencioso.
- **El cuentagotas dejó de frenar.** El guard de cadencia compara contra
  `_hours_since_last_publish`, que crece sin límite si nada se publica: con todo
  fallando dejaba pasar SIEMPRE, y el cron de cada 15 min intentó 96 veces al día.
  Los 47 posts se condenaron en día y medio, no en once. Cerrado por tres sitios:
  `RETRY_COOLDOWN_H` (6 h) en `_publicable()`, `_pending_count` cuenta también los
  `failed` con intentos, y `due_pinned` ya no gotea encima cuando ninguno salió.
- **No lo vigilaba nadie.** `publish_next` sale con `exit 1` al fallar, pero ese
  código se lo traga el cron y acaba en un log de 8 MB. `scripts.instagram.notify_health`
  (cron 09:20 UTC) avisa por correo. Va aparte del digest de las 09:15 **a
  propósito**: aquel no manda nada si no hay erratas ni posts por revisar, así que
  una caída de IG en semana tranquila habría quedado silenciada otra vez.

El cortacircuitos (`publisher.publicacion_bloqueada`) **no guarda ningún flag**: se
deduce de `last_attempt_at` + `error_code` de la propia cola, así caduca solo y
nadie tiene que acordarse de apagarlo. Abre con un código global conocido, o por
RACHA de `GLOBAL_STREAK` items distintos —esa racha es lo que hace asumible que un
código desconocido gaste intento—. Y no hace falta sondear para saber si se
levantó: al caducar la ventana, el siguiente intento real hace de sondeo. Son 4
intentos al día en vez de 96, y como las URLs de Cloudinary están persistidas,
ninguno vuelve a subir nada.

Para repescar lo condenado: `python -m scripts.instagram.recover_failed --dry-run`.
Devuelve lo evergreen y **descarta la actualidad**, porque una noticia de hace tres
semanas publicada hoy engaña sobre cuándo pasó. Limpia `publish_at`/`publish_on`
vencidos, que no es cosmético: `due_pinned` publica de una tacada todo lo vencido
sin pasar por el cuentagotas, y repescar con las fechas viejas volcaría la cola
entera al feed de golpe. Y va por tandas (`--limit`, 4 por defecto) para no pasar
de `BACKLOG_THRESHOLD` y disparar el modo atasco.

Ojo con dos cosas al tocar esto: el `MetaError` **se pierde en cuanto alguien
escriba `f"...{msg}..."`** en el camino —por eso `post_carousel` reetiqueta con
`_prefijar`, y hay un test que lo vigila—, y `notify_health` no puede fiarse de
`published_at` a secas: si no se publicó nunca es `NULL` y una instalación nueva
se quedaría muda para siempre.

## Optimizar una ficha no es escribir una nueva

Todas las oportunidades de CUERPO se tiraban para atrás. Reproducidos los rechazos,
**el gate tenía razón**: el motor escribía «La Conexión Filosófica de Interludio» o
«lucha interna, resistencia emocional». Aflojar el listón habría publicado eso.

El fallo estaba antes: **el motor no buscaba lo que la gente pregunta**. No existía
ni una búsqueda por CONSULTA en todo el camino —`gather_entity_dossier` ni siquiera
acepta una— y el corpus tenía guardado lo que respondía de verdad: para «ama ama y
ensancha el alma significado», una anotación de Genius que explica la estrofa y una
entrevista a **Manolillo Chinato**, el autor del poema.

`ModoOptimizacion` (en `augment_deep`) lo construye **solo** `prepare_draft`. La
generación de fichas nuevas no se entera: allí nadie mira antes de publicar.

- **`corpus_for_queries`** busca por la consulta. Umbral 0.45 y dos filtros que el
  parecido no cubre: la prensa vetada seguía indexada (Rockdelux entró a 0.56) y un
  vecino semántico que no menciona nada de lo que se preguntaba no lo responde (un
  corte de Radio Nacional puntuaba más que Chinato). **El material ajeno ya NO se
  cita** (desde el 19-10-2026, ver «La voz es nuestra»): es FONDO, orienta y no se
  nombra.
- **Se dejó de penalizar el crecimiento**, que estaba en el código y no en la
  calidad: el linter contaba repeticiones en absoluto, el juez leía 9.000 caracteres
  y lo añadido va al final (podía puntuar sin haberlo leído, con el aviso del linter
  empeorado por lo que no veía) y la comparación era `<` estricto contra un juez cuya
  varianza está medida aquí. Ahora hay `spotlight`, densidad y tolerancia.
- **La válvula (APAGADA desde el 19-10-2026)**: lo que el editor jefe rechazaba salía
  igual con el veredicto colgado. Criterio de David: ampliar una página publicada
  tiene que mejorarla, nunca empeorarla, así que un rechazo es `noop`.
  `ModoOptimizacion(valvula=True)` sigue existiendo, pero nadie la abre.

**Abre el juicio sobre si merece leerse, no sobre si es verdad.** Siguen bloqueando
la verificación factual, la no-invención, la no-pérdida y los versos: `lyric_guard`,
que no corría sobre las fichas SEO, corre aquí y cazó un verso inventado en la
primera pasada. Y **mide el DELTA**: su primera versión condenaba a Interludio para
siempre por una cita del libreto ya publicada que no es un verso.

Resultado de la primera tanda real: de 0 borradores a **3 de 6**, y los 3 que no
salen es por no tener material o por citar un verso que no existe.

Ojo con el clasificador: `classify_queries` recibe ahora los **alias** de la BD
(`nombre_alias_index`). Sin ellos, una página que dice «Robe» no cubría «Roberto
Iniesta» y se pedía contenido que ya estaba — 2 de 15 oportunidades, una con 316
impresiones sobre una ficha que tiene la letra entera.

## El title representa la página; la description busca el clic

Criterio de David (22-09-2026), después de rechazar el primer borrador del circuito:

- **El title representa el contenido de la página.** Se optimiza para el término
  principal y, si además se puede hilar otro, bien; **si no se puede, no se fuerza**.
  Nunca se cambia el sentido de un title para colocar una keyword. El borrador que lo
  destapó proponía «Miembros y origen de Barricada: El Drogas y Piedrafita» para una
  página que va del grupo, no de sus miembros.
- **La description no es un elemento de ranking: es lo que capta el clic.** Promete lo
  que se va a encontrar; no resume. «Barricada, grupo musical de Pamplona. Miembros
  clave: … Influencia en bandas como Extremoduro» son tres sintagmas sin un verbo.
- Lo que él escribiría: `Barricada: miembros, historia y legado del grupo de rock
  español` y «Conoce todos los datos de este grupo mítico de rock español y su
  relación con Extremoduro: miembros, historia y legado».

Todo eso vive en **`app/services/seo_style.py`**, que es la ÚNICA fuente: antes había
catorce caminos escribiendo un title con cinco prompts distintos y tres longitudes de
description en circulación (155, 158 y 160), así que cambiar el criterio exigía
acordarse de catorce sitios. Los dos textos de David están congelados como fixture en
`app/tests/test_seo_style.py`: **si alguien toca una guarda y su texto deja de pasar,
la guarda está mal, no el texto.**

La causa raíz no era el modelo: **se lo ordenaba el motor**. En cinco sitios el prompt
pedía la keyword «al INICIO del meta_title», y el `target_keyword` de Barricada es
literalmente `Barricada grupo`. Ahora el término se **cubre**, no se pega: el title de
David cubre `Barricada grupo` entero sin contenerlo.

Cuatro cosas que conviene no deshacer:

- **Ya no se trunca en ningún sitio.** El `[:60]` partía palabras («…amor y libe») y
  es la razón por la que existía `optimize_meta`. Medido: al title de David, de **64
  caracteres**, le quitaba «español». Los topes son dos — `TITLE_TARGET` (60, lo que
  se pide) y `TITLE_HARD_MAX` (65, lo que se rechaza) — y si no cabe limpio se deja
  vacío y lo cubre la plantilla. Su description, de 119, tampoco llegaba al mínimo de
  125 que exigía el prompt: **las constantes contradecían el criterio**.
- **La anti-invención mira cifras y nombres propios, no todas las palabras.** Su
  primera versión tumbó la description de David por «todos», «datos» y «mítico».
- **`letra` SÍ se veta pegada (David, 11-11-2026)**: la excepción del 22-09 quedó
  superada al ver «Plasencia Robe: Cuna de Extremoduro…». La keyword se CUBRE, caso a
  caso y en español correcto («Letra de Desarraigo, de Extremoduro», «La Plasencia de
  Robe…»). `seo_style.keyword_pegada` mira la JUNTA del `target_keyword` con su
  modificador (extremoduro, robe, grupo, sello, letra, significado…) sobre el title
  crudo: la coma de «La ley innata, disco de 2008» la rompe. También bloquean las
  `FORMULAS_VACIAS_TITLE` («explora», «su impacto»…) y el Title Case, también tras los
  dos puntos; un nombre propio se reconoce por salir en mayúscula en mitad de una frase
  del cuerpo (saltando enlaces y cursivas) o por ser del catálogo. Lo publicado lo
  repasa `scripts/seo/humanize_titles.py` por tandas (reason «titles humanos»): cada
  title nuevo cubre todas las consultas protegidas de GSC que cubría el viejo.
- **Lo que no se puede verificar va al prompt, no a una guarda.** La description
  publicada de Barricada tiene verbos, cabe y cita el diferencial, y aun así es un
  resumen. Eso es un **aviso** que viaja al correo y al panel, nunca un bloqueo.

## Una página cambiada hace poco no se vuelve a tocar

Del 11 al 17-11-2026 se cambió el title de 339 páginas, y 178 lo cambiaron dos o tres
veces en una semana (Golfa, cuatro en seis días). Cuatro caminos escribían a la vez sin
verse: titles humanos, su v2, los headings y las oportunidades `meta`. Varias perdieron
su consulta principal el día exacto del cambio (La vereda de la puerta de atrás, de unas
90 impresiones al día a unas 10). `ranking_guard` daba el title nuevo por bueno, pero
sacaba las consultas de un volcado de GSC que acababa el 02-10, y las de La vereda
nacieron el 03-11.

Criterio de David (20-11-2026): **28 días sin tocar title, description, H1 ni headings**
de una página que los cambió. `app/services/cambios_recientes.py` es la única respuesta
a "¿se puede tocar?":

- Lee `page_changes` (lo que el monitor vio cambiar en lo servido) y
  `content_revisions` (la copia de cada camino, que cubre el día que tarda el monitor).
- **Oportunidades `meta`**: no se detectan, no se preparan y no se aplican sobre una
  página en enfriamiento. No es un `noop`: se quedan como están, con el motivo y la
  fecha, y vuelven solas. En `run_prepare` se apartan antes del límite, o ocuparían
  las plazas de cada pasada del cron.
- **Fusiones**: entran, pero sin renombrar headings, sin reescribir la intro y sin
  title ni description nuevos.
- **`humanize_titles` y `humanize_headings`** se saltan esas páginas.
  `--forzar-enfriamiento` existe para la revisión página a página con el OK de David.
- **Un volcado de GSC de más de 14 días no protege nada** (`volcado_caducado`): con
  `--apply` los dos scripts se niegan a correr, y la fusión no renombra.

Sin la guarda, a propósito: las ediciones a mano del panel y los scripts manuales de
regeneración (`optimize_meta`, `flagship_expand`, `regenerate_*`). Ninguno va en el cron.

## Los headings son para el lector, siempre

Criterio de David (10-11-2026): «Paco Doniga antes de Dosis Letal: su etapa en
Indecisión Momentánea» no es natural. Los headings tienen que sonar humanos **siempre**.
Otra vez lo ordenaba el motor: el esquema de `generate_deep` pedía «<H2 concreto sobre
{subject}>» y los bloques de keyword pedían meterla «en algún H2». Medido ese día: 47 de
50 fichas de persona y 131 de 153 canciones repetían el sujeto en dos o más H2.

- La regla vive en **`seo_style.PROMPT_HEADING_RULES`** (+ `EJEMPLOS_ORO_HEADINGS`), y
  la usan todos los caminos que escriben headings: `generate_deep`, `augment_deep`,
  `merge_deep`, `news_research`, `content_generator` y `generate_flagship`.
- **`seo_style.heading_verdict`** es la guarda determinista. El nombre del protagonista
  va en **uno o dos** headings, metido con naturalidad (David, 10-11-2026: «mete el
  nombre o la entidad objetivo de manera natural»): bloquea si está en más de dos, en
  ninguno, o en el molde «Sujeto: tema». Avisa de las mayúsculas tras dos puntos.
  `generate_deep` reescribe el esquema UNA vez si bloquea. Un heading nuevo tampoco
  puede meter un nombre o una cifra que su sección no diga.
- **`ranking_guard.renombre_permitido(..., sujeto=)`** mide la cobertura sin el nombre:
  quitarlo de un H2 no pierde ninguna búsqueda, porque ya va en el title y el H1. Sin
  esto, ningún heading forzado se podía arreglar.
- `scripts/seo/humanize_headings.py` reescribe los de lo ya publicado. Solo cambia las
  líneas `## ` (comprobado línea a línea), conserva el heading que perdería una
  búsqueda protegida y guarda `content_revisions` antes de aplicar.

## Lo que Google dice que falta no siempre es contenido

El correo de los lunes llevaba meses siendo **solo un informe**: listaba URLs en
*striking distance* y remataba pidiendo ejecutar `gsc_optimize --apply` a mano.
Nadie lo ejecutaba, y el `--apply` además regeneraba el cuerpo entero incluso
cuando lo que fallaba era el title. Ese `--apply` está **retirado**.

Lo que decide la acción ya no es la posición, es **medir qué cubre la página**.
Medido el 21-09-2026 contra lo publicado, las tres URLs que el informe ponía
arriba ya tenían el title y la description impecables —la de `interludio` abre su
description con el verso «Dejo las ventanas sin cerrar…» y se lleva 0 clics—: no
les falta contenido, les falta posición. Por consulta con impresiones reales:

| dónde está respondida | acción | consultas | impresiones |
|---|---|---|---|
| en ningún sitio | `body` → `augment_entity --gap-hint` | 131 | 3.087 |
| en el cuerpo, no en la metadata | `meta` → `propose_meta` | 183 | 4.185 |
| en el cuerpo **y** en la metadata | ninguna: es posición | 266 | 12.176 |

El tercer grupo es el más grande y es el único sin acción honesta posible.
**Sale del circuito, pero se cuenta en el correo**: callarlo haría parecer que el
sitio tiene menos margen del que tiene.

`seo_opportunities` sostiene la aprobación en **dos fases** (`detected → approved
→ drafted → applied`): el primer clic autoriza a PREPARAR y el segundo a
PUBLICAR, con un correo de antes/después en medio. Los dos clics viajan en tokens
JWT distintos (`action` dentro del token), así que reenviar el primer correo no
puede publicar nada. La cola se ve en `/biblioteca/admin/seo/oportunidades`.

Tres cosas que conviene no deshacer:

- **La guarda anti-invención de la metadata mira cifras y nombres propios**, no
  todas las palabras. Su primera versión tumbó una description correcta por el
  verbo «cuenta», y una guarda que rechaza lo bueno acaba apagada. Lo que se ha
  inventado aquí alguna vez son datos: un año falso, un homónimo.
- **Una consulta no se compara token a token.** «letras de extremoduro
  desarraigo» en la página que tiene la letra mandaba a escribir lo ya escrito: el
  cuerpo dice «letra», en singular. Hay lista de modificadores de búsqueda
  (`letra`, `wikipedia`, `youtube`…) y cotejo por prefijo de 5 caracteres.
- **Aplicar comprueba que el cuerpo sigue siendo el del borrador.** Entre preparar
  y pulsar pueden pasar días, y aplicar a ciegas pisaría lo que escribiera otro.

Un `noop` es un resultado legítimo y frecuente: si el corpus no respalda nada
nuevo, el gate anti-paja lo tumba (medido: solo 45 de 153 canciones tienen
material para ampliar). Esos también van en el correo, con su motivo.

## Una propuesta del blog puede ser una ampliación

Criterio de David (19-10-2026): antes de escribir un post por una keyword hay que
mirar si ya hay una página que la responde o que Google ya asocia a ella. Medido
ese día en `gsc_page_queries.json`: «integrantes de extremoduro» (#484) la
posiciona **`/personas`** (886 impresiones de esas variantes, pos. media 8,2) y no
`/extremoduro`; «qué género es extremoduro» (#485) la gana `/extremoduro` (pos. 6,8)
y ya había **un post** compitiendo. Ninguna guarda comparaba una propuesta con lo
publicado: `_covered_tokens` solo conoce canciones y discos.

`app/services/content_placement.py` decide **ampliar X / contenido nuevo** con
evidencia, determinista y sin «porcentaje de éxito» (no hay con qué medirlo):
dueño en GSC (≥ 50 % de las impresiones de la propuesta en pos. ≤ 20) → página
nuestra en el top de la SERP → parecido semántico (`pages_v1`, que llena
`scripts/seo/embed_pages.py` en el cron de las 03:30). Los umbrales semánticos son
**provisionales** y esa rama nunca da confianza «alta». Las páginas en código
(`PAGINAS_CODIGO`) cuentan para no canibalizarlas aunque no se puedan fundir.

El panel y el correo de los lunes traen la recomendación, la evidencia y el
selector (en el correo, un botón por destino; el destino va DENTRO del JWT).
**Fusionar solo PREPARA**: crea una `SeoOpportunity` con `action="merge"` y sigue
el circuito de dos fases de siempre. «Aprobar en bloque» se salta lo que propone
ampliar, y «publicar los limpios» no se lleva ninguna fusión.

El motor es `scripts/seo/merge_deep.py`: un plan estructurado (insert / rename /
intro / puente / media) que se monta de forma determinista, así que lo que no se
toca queda idéntico byte a byte. `app/services/ranking_guard.py` protege lo que
ya posiciona: un heading solo cambia si el nuevo cubre lo que cubría el viejo, y
la página entera no puede dejar de cubrir ninguna consulta con clics o en pos.
≤ 20. **En la primera muestra real retiró una intro reescrita** que soltaba
«miembros», la palabra que cubre «miembros de extremoduro» (329 impresiones).

Cuatro cosas que conviene no deshacer:

- **`quitar_metatexto`.** La primera muestra escribió «estos nombres responden a
  las búsquedas «integrantes de Extremoduro»…». Eco de las instrucciones: se
  limpia por texto, además de prohibirlo en el prompt.
- **La formación sale de `band_memberships`**, nunca del modelo. Ojo: la BD local
  está desfasada y CONTRADICE a prod (Salo); las muestras se sacan de prod.
- **`content_revisions`** guarda la página entera al aplicar y es lo que usa
  «revertir». `before_body` no sirve de backup (se re-sella al re-preparar).
- **`/personas` vive en la BD** (`seo_content`, `entity_type='page'`) para poder
  ampliarse. La migración sembró EXACTAMENTE el title, la description, el H1 y la
  intro que tenía en código: es la página que posiciona.

**Cada keyword va a su página** (fusión v2, 19-10-2026). El borrador #40 metió
«necesito droga y amor» en `/extremoduro`. `content_placement.repartir` decide por
keyword, por este orden: lo que Google ya asocia (dueño en GSC en pos. ≤ 20), el título de
una canción o un disco (`kw_attribute.dueno`) y el parecido. Agrupa por destino, y
cada grupo trae su selector (ampliar / contenido nuevo / omitir) y su botón en el
correo. Un grupo **«ya cubierto»** (cuerpo + meta + top 10) recomienda omitir:
falta posición, no contenido. Las keywords se pueden **desactivar** a mano en el
panel: quedan tachadas y no vuelven a proponerse.

**Ampliar es mejorar o no hay borrador.** Lo que una sección ya responde se
**enriquece en su sitio** (op `enriquecer`), no se duplica en otra sección. El juez
lee `extracto_local` (el esquema de la página + la sección y sus vecinas), no
`body[:9000]`: sobre `/extremoduro` puntuaba el «antes» con un 18 «porque queda
truncado». Lo nuevo le llega solo por `spotlight` (si va también en el contexto, lo
ve dos veces y lo llama repetido). Cada operación pasa por el juez, y si no mejora se
reescribe con sus motivos delante (2 vueltas) o se quita. Sin válvula.

`seo_queue --watch` (lo lanza `gsc_weekly.sh`) compara los 28 días de después de
cada fusión con los 28 de antes, en la misma página y sin el día del cambio. Las
ventanas las baja la Mac (`scripts.seo.merge_watch exportar/descargar`), porque el
token de GSC vive allí. Avisa de las protegidas que caen más de 5 puestos y de las
que desaparecen, y da la página frente al sitio entero, las búsquedas que más
pierden con su posición, lo que la fusión quería ganar y si la página se volvió a
tocar dentro de la ventana. Solo avisa: revertir es un botón. Hasta el 23-11-2026
comparaba contra el volcado de 12 semanas, que mezclaba el antes con el después, y
callaba lo que desaparecía.

## Una búsqueda es una intención, y un verso es de su canción

Revisando el panel del blog (26-10-2026), David encontró la misma búsqueda en dos
sitios («conciertos ariel rot» a su ficha y «ariel rot conciertos» a un post nuevo),
un verso mandado a otra página («soy evaristo el rey de la baraja» → /temas/religion)
y dos ampliaciones de la misma página que daban error. Las causas, y lo que no hay
que deshacer:

- **Se decide por intención, no keyword a keyword** (`content_placement.clave_intencion`:
  la firma sin años ni modificadores). Todas las variantes toman la ruta más fuerte que
  consiga cualquiera de ellas, y el parecido se mide sobre la intención entera. Antes la
  última señal era el embedding de la keyword SOLA, y el orden de las palabras bastaba
  para cruzar el umbral.
- **Un verso es de la ficha de su canción** (`app/services/verse_match.py`): ≥4 palabras
  seguidas de una línea de UNA composición, con ≥2 palabras de 4+ letras y cubriendo la
  mitad del contenido de la búsqueda. Medido sobre las 2.526 consultas de GSC: casan 191,
  y los falsos positivos eran TÍTULOS de disco que también son verso («tú en tu casa,
  nosotros en la hoguera» → La Hoguera). Por eso **el título va antes que el verso**. Y
  «no», «me» o «da» no están en ninguna lista de vacías: «y que no me» casaba.
- **Título y verso van por delante de GSC.** Cuando la búsqueda nombra una canción o un
  disco, que Google enseñe hoy otra página es CANIBALIZACIÓN, no dueño, y la evidencia lo
  dice. GSC sigue mandando en todo lo demás («integrantes de extremoduro» → /personas).
- **Una persona o un grupo con ficha** atrae la búsqueda que lo nombra, con confianza
  media. Robe y Uoho quedan fuera: todo el sitio va de ellos.
- **Si el cuerpo (o la letra) ya responde, no se amplía** (`falta_meta`): lo que falta es
  title/description o posición, y eso es del circuito SEO. La ficha de Jesucristo García
  ya tiene el verso de Evaristo; ampliarla no tenía nada honesto que añadir.
- **Un destino, una fusión, todo o nada** (`content_merge.aplicar_plan`): los grupos que
  van a la misma página se funden antes de llamar a `start_merge`, y si un destino está
  ocupado no se escribe nada. Una fusión `failed` sin reintentos ya devolvió sus keywords
  y no bloquea la página.
- **Las búsquedas de descarga están prohibidas** (`kw_normalize.es_descarga`): no entran al
  pool, ni a las ideas, ni cuentan en las propuestas guardadas.
- Si lo que responde es una página **en código**, se recomienda quitar las búsquedas, no
  escribir un post que la canibalice. Se reactivan con un clic cuando pase a la BD.

Para medir un cambio de reparto **antes de mergear**, contra las propuestas reales de
prod y sin desplegar: `docker compose … run --rm --no-deps -T -e PYTHONPATH=/app -v
/tmp/x/content_placement.py:/app/app/services/content_placement.py:ro api python
/tmp/x/script.py`. Así se vio que cambiaban 3 de 5 propuestas, y cuáles.

**Una ampliación sin material se cierra, no vuelve** (09-11-2026). Kabezabolo se
intentó 4 veces y Ariel Rot 2: el `noop` llamaba a `release_proposal`, el reparto
volvía a recomendar la misma página y el correo invitaba a aprobarla otra vez. Ahora,
si la causa es `sin_material`, `sin_plan` o `no_mejora`, `cerrar_por_noop` tacha las
búsquedas con su causa y `noop_path`. La propuesta sigue con sus otros grupos o pasa a
`discarded`, y «Recuperar» las reactiva sin esa página (`vetar_rutas`). Los `noop` de
una guarda sobre el texto siguen devolviendo la idea al banco. **Un fallo de OpenAI
no es un `noop`**: `planificar` devolvía `{}` y eso era «nada que añadir». Ahora
`FalloTecnico` → `failed`, y el cron de las 05:20 lo reintenta. Y en la ficha de una
persona la cobertura se mide **sin su nombre** (`sin_sujeto`): «canciones de X» se
quedaba solo en el nombre y tiraba todas las secciones del plan.

## La voz es nuestra: no se nombra a editores externos

Criterio de David (19-10-2026), al tumbar el primer borrador real de una fusión
(#40 → `/extremoduro`): «El blog javitojavierito recoge…», «Mikel López Iturriaga,
en El País…», «el análisis de Juancares en YouTube…». **Nunca.** El contenido es
propio, hecho con el corpus. No era el modelo: `corpus_for_queries` etiquetaba cada
pasaje con «cítalo como «…»», contra lo que ya decía `voice.py`.

- **Solo Robe se cita, y con su medio** («Robe contó a RockFM que…»). Excepción
  obligatoria: setlist.fm y MusicBrainz, cuyos términos exigen la atribución.
- **Lo propio se afirma, lo ajeno orienta.** `corpus_for_queries.separar_material`
  parte el dossier por la etiqueta de cada bloque: lo propio es la letra, los
  créditos, los hechos duros, la biografía autorizada, lo verificado, los versos, el
  grafo, el consenso destilado y la voz de Robe; el fondo son las transcripciones,
  los blogs, los foros, Genius y la prensa. El verificador (`_verify_section`) solo ve
  lo propio.
- **Un dato ajeno se escribe solo si se corrobora** (`corroborar`): contra lo propio
  o con `web_verify.classify_fact`, sin aceptar como evidencia el mismo texto. En la
  primera prueba descartó «la tocaron por última vez el 13-11-2004 en Salamanca»,
  que solo traía un análisis de YouTube. Lo descartado sale en el antes/después.
- **`app/services/source_guard.py` lo vigila por texto**, y no lleva red ni LLM. Las
  fusiones y las ampliaciones quitan la frase (si la sección vivía de la cita, se
  descarta). En el blog va a revisión con `blocked_by="fuentes"`, porque borrar «según
  X, el concierto será el 5 de junio» se llevaría el dato. En Instagram es un fallo
  de estilo con reintento.
- **Sin barrido** de lo ya publicado: es decisión de David. Se midieron ~100 fichas y
  15 posts con alguna mención, por patrón (recuento grueso).
- **Un juicio no se corrobora por tener sus nombres en casa.** El borrador de
  `/personas` afirmaba que «Robe fue el único miembro estable» (falso: Uoho, Cantera y
  Colino siguieron hasta 2014). Pasó porque la comprobación contra lo propio solo mira
  cifras y nombres propios. Ahora contra lo propio solo vale un dato datable; lo
  cualitativo («único», «siempre», «el mejor»…) va a la web. Y **una objeción factual
  del juez bloquea aunque suba la nota**: aquí la había señalado y la nota subía de 0 a
  58.

Dos trampas de la guarda que conviene no deshacer. Los medios con nombre de frase
(«El País», «El Mundo», «Público») solo cuentan escritos con su mayúscula, porque
si no caen «todo el mundo» o «el público cantaba». Y los nombres de
`sources.yaml` que son frases del tema («La historia de Extremoduro») se ignoran:
lo que importa de verdad está en `_ANALISTAS`.

## Una persona sin ficha publicada no existe

Hasta el 10-11-2026, dar de alta a alguien en `persons` para preparar su ficha la
publicaba al instante: `/personas/<slug>` respondía 200 con solo Wikidata, y la
persona entraba en el hub, en los miembros del grupo, en la formación de los discos,
en el buscador y en el autolink de todos los cuerpos. `app/services/person_visibility.py`
es la única regla y todos esos caminos tiran de ella: **sin `seo_content` publicado,
404 y nadie la enlaza**. Es lo mismo que ya hacía `url_resolver._publicado` con los
enlaces. Ese día las 48 personas de prod estaban publicadas, así que no cambió nada
visible.

`song_credits` guarda también **coros y voces** (`data/vocal_credits.yaml` →
`scripts/seed_vocal_credits.py`, de los créditos de Wikipedia). Eso es interpretación,
no autoría: `credit_roles.ROLES_INTERPRETACION` impide que cierre una errata de
autoría o que el consenso dé a alguien por «ya acreditado». Salen como `contributor`
en el JSON-LD de la canción y como arista `vocals_by`. **No pasan por el consenso**,
que no es reproducible.

`generate_deep` verifica cada sección contra **lo propio más lo ajeno corroborado**
(`_material_afirmable`). Antes el verificador veía el fondo (transcripciones, blogs,
prensa) y daba por bueno lo que solo traía un tercero.

Los testimonios de primera mano que David aprueba van a `data/reference/` (ver
`testimonios_plasencia_1987.md`). Entran al dossier como material propio y se escriben
como lo que esa persona cuenta. Ojo: el motor lee **toda línea de más de 40 caracteres
que nombre a la entidad**, así que en la cabecera no puede haber nombres ni rutas.

## Un directo no duplica sus canciones

Los discos que **no** son de estudio (`kind` en `live | compilation | single`) no
tienen filas `Song` propias: su tracklist vive en **`album_tracks`** y cada corte
apunta con `song_id` a la grabación **original** de estudio. La relación
canción↔disco es N:M y `songs.album_id` solo modela 1:N; sin esa tabla había que
duplicar la canción, y eso pone en Google dos páginas casi idénticas compitiendo.

Se vio con números al dar de alta los dos «Grandes éxitos y fracasos» (01-08-2026):
33 cortes de los que **29 ya estaban publicados**. Con `album_tracks` los dos
discos suman 2 páginas de álbum y **cero** páginas de canción.

- Poblarlo: `python -m scripts.seed_album_tracks --album-slug X` (tracklist de
  MusicBrainz). Casa por título exacto → alias sin sufijo `(...)` → catálogo del
  otro artista (Robe toca temas de Extremoduro en sus directos, `exact_cross`) →
  aproximado con ratio ≥0.85 **y** longitudes parecidas. El freno de longitud no
  es cosmético: sin él «Extremaydura» casaba dentro de «Villancico del Rey de
  Extremadura». Lo que no casa se guarda **sin enlazar**; nunca se adivina.
- `is_rerecording` se marca comparando el MBID de grabación con el del original.
  Es el dato que acredita que un recopilatorio aporta material y no es relleno de
  sello: 10/15 en el Episodio primero, 14/18 en el segundo, 9/9 en el directo.
- La API manda `path`, `from_album`, `from_year` e `is_rerecording` por corte. El
  frontend **debe** usar `path`: componer la ruta con el álbum actual da 404.
  Va en las dos plantillas, pública y `/biblioteca` (paridad).
- `deep_research._hard_facts` inyecta el tracklist real con su disco de origen.
  Sin eso el motor escribía sobre un disco cuyo contenido no conocía.

## Las slides no las escribía nadie

`carousel._frases` era un `re.split()` por puntos sobre el resumen que cogía las
tres primeras frases de más de 40 caracteres y les ponía «CLAVE 01» encima. El
carrusel no tenía autor, y de ahí salían «Un Canto a la Libertad» y «La
Evolución Musical de Extremoduro», que están publicados.

Faltaban tres cosas, y ninguna había que inventarla:

- **La voz.** `voice.build_system_prompt` la usan blog, fichas y consultorio;
  Instagram tenía un system prompt propio, defensivo, sin una línea sobre quién
  lee. Ahora hay `family="instagram"`, así que IG hereda las reglas duras del
  sitio (nombre, raya larga, no inventar, no presenciar, 4 líneas de letra). Lo
  que NO se le pasa es `speech_style()`: ese manual es de cómo habla ROBE, y en
  IG Robe no habla — es del consultorio y ahí se queda.
- **El material.** `instagram/material` reúne los pasajes del corpus que
  responden al tema y el dossier de las entidades del catálogo. Devuelve dos
  montones que no son lo mismo: `prompt` (todo, lo ajeno como FONDO sin nombrar,
  para escribir) y `verificable` (solo nuestras fichas, para las guardas). Un
  análisis de un tercero orienta de qué hablar y es una fuente pésima para dar
  por buena una relación nueva.
- **El juicio de si merece leerse.** `caption_guard` dice si es VERDAD;
  `tono_guard` dice si dice algo. Sus fórmulas son literales medidos en
  producción, y **viajan también al prompt**: que la guarda conozca una lista y
  el prompt no es hacer que el modelo la adivine a base de rechazos.

**El texto nuevo pasa por las guardas.** `newsroom.texto_publicado` incluye las
slides y el cierre. Mientras eran un troceo del caption daba igual —ese texto ya
estaba revisado—, pero en cuanto alguien las escribe son texto nuevo, y texto
nuevo sin gate es por donde entró el post de Guardiola.

Evergreen y blog entran al mismo camino. Su texto de partida sigue intocable (un
verso es de quien lo escribió, y en `quote` la tarjeta lleva el verso: dejar que
el modelo le pusiera título daba «Lágrimas Invisibles» encima de una letra de
Robe). **Sin material no se llama al modelo**: la regla no era «no usar IA», era
«no inventar».

Dos falsos positivos medidos, los dos tumbando noticias legítimas:

- Se le pedía al artículo que demostrara «Robe — versionó a — Extremoduro»,
  porque las dos están siempre en `_entidades_conocidas`. Una relación entre dos
  entidades DE CASA no es una afirmación nueva: es de lo que va la web.
- Un solo reintento para todo. Ahora mentir y sonar a molde se distinguen
  (`Veredicto.estilo`): a un «no escribas "la esencia de Robe"» se le puede
  hacer caso y se da un intento más; el listón de los hechos no se mueve.

Ojo con los topes de las slides: están calibrados contra slides reales, no a
ojo. Con el mínimo en 70 caracteres se descartaba «Pablo Recuero Pérez dirige y
arregla el espectáculo sinfónico» (62), que es justo el dato que se pide.

## Un clip se elige solo, pero no se publica solo

Lo único manual que quedaba era ver el vídeo y teclear `desde` y `hasta`. Todo
lo demás ya estaba: montaje 9:16, veto de canales, atribución quemada, retirada
en un paso y el daemon de la Mac.

**Los tiempos estaban ahí y se tiraban.** Whisper los devuelve con
`verbose_json` y los subtítulos de YouTube traen `start` y `duration`; los dos
caminos aplanaban a texto corrido. Ahora viven en `source_segments`, con el
offset del troceo sumado — sin él, los tiempos del segundo trozo mienten en
veinte minutos. Consecuencia medida: de las 16 entrevistas del corpus, **15 se
recuperaron gratis** desde los subtítulos (`scripts.research.backfill_segments`,
que prueba primero lo gratis y solo paga Whisper con `--whisper`).

**El veto de canal pasa a ser previo** (`video_assets`): antes solo se conocía el
canal real tras descargar, y un preselector así quemaría descargas e intentos.
Sin metadatos no se da por bueno: no saber de qué canal es un vídeo es lo que el
veto tiene que atrapar.

**`clip_picker`** puntúa ventanas de 20-45 s por densidad de habla, menciones del
catálogo, primera persona y limpieza del corte. La frontera se CLASIFICA
(`puntuacion` / `pausa` / `aproximada`) en vez de disfrazarse de exacta: los
subtítulos automáticos llegan sin puntuación, y dar un corte por limpio porque
no se encontró un punto sería justo al revés. Dos cosas que la primera pasada
real destapó: dos de los cinco mejores candidatos eran «bienvenidos al canal», y
se elegían tramos del arranque, que son de quien sube el vídeo.

**El orden importa**: `propose_clips` encola en `proposed` (fuera del goteo), el
daemon lo monta, y SOLO ENTONCES `notify_clips` manda el correo con el vídeo
real. Avisar antes sería pedir que se apruebe una idea. Un botón por clip, nunca
«aprobar todos». Al aprobar entra en la cola por el final y sale con el resto; al
descartar se retira de Cloudinary.

Lo que dice un tramo sirve para ELEGIRLO, no para afirmarlo: el título del post
sale de la procedencia (vídeo y canal), no de resumir la transcripción, que trae
erratas conocidas. Y los medios grandes (Movistar+, RTVE, EL PAÍS, RockFM) no se
vetan —no son discográficas— pero sí se **marcan** en el correo: se reclaman
antes que el clip de un fan, y quien aprueba merece saberlo.

**Un tramo rechazado no vuelve** (09-11-2026). `_tramos_usados` cuenta `retired`
(solo se llega ahí por decisión de una persona). Antes el tramo volvía como clip
nuevo y 5 acabaron publicados con un clic en la copia. `_canciones_usadas` **no**
cuenta `retired`, a propósito (23-09): tras rechazar un corte malo, otro corte de esa
canción puede salir. Descartar desde el panel pasa por `video_clips.descartar`, que
retira el clip igual que el correo.

### Cuando un clip no se baja, el orden de diagnóstico

`ffmpeg exited with code 8` ya significa **cuatro cosas distintas**, y el
mensaje no distingue. Los clips llevaban semanas sin poder bajarse (también el
alta manual del panel; no lo rompió la automatización). Medido el 23-09-2026
aislando cada variable:

1. **¿Está yt-dlp al día?** Con 2026.7.4 todas las descargas daban 403, con y
   sin tramo, con node y con deno. Subir a 2026.8.19 lo arregló. YouTube lo
   rompe cada pocas semanas: **mirar esto primero siempre**.
2. **¿Está el challenge solver?** Sin `remote_components: ["ejs:github"]` la
   lista de formatos viene SIN VÍDEO (0 frente a 32 medidos) y se baja solo el
   audio; el montaje muere con un filtergraph que no menciona YouTube.
3. **node ya no vale como runtime**: yt-dlp solo habilita deno, que va en el
   `Dockerfile` de desarrollo (allí corre el daemon).
4. **El códec**: este ffmpeg baja el VP9 y no lo decodifica —ffprobe dice
   «h264» y no entrega un fotograma—, así que se pide H.264 por delante.

Bug propio que escondía los tres primeros: el `outtmpl` fijaba la extensión
(«crudo.mp4»), el audio pisaba al vídeo y el merge se quedaba sin partes.

`_tiene_imagen` intenta DECODIFICAR un fotograma en vez de preguntar a ffprobe
si hay stream, y su error nombra las dos causas conocidas.

## Un clip es un MOMENTO de un concierto

El pipeline de clips (montaje 9:16, veto de canales, atribución quemada,
retirada, daemon de la Mac, un clic por clip) funcionaba, pero apuntaba al
material equivocado: sacaba tramos de entrevistas, y el primero que llegó al
correo era un locutor de radio presentando una canción. Lo que se quiere es un
estribillo con el público cantando, Robe hablando desde el escenario, un solo o
la entrada de un tema, **y que el texto diga de qué momento va y dónde y cuándo
fue**.

**Se midió antes de construir**, porque la memoria del proyecto lo daba por
imposible («las transcripciones de CONCIERTOS están garbleadas») y por eso se
había descartado un setlist matcher. Medido sobre tres conciertos de 1992, 1997
y 2024: **se identifica el 71% de los segmentos con voz** casando contra la
letra de la BD, y en el peor audio (Cáceres 1992) el 80%. Coste: 0,11 $.

Las piezas, y lo que cada una no debe perder:

- **`concierto_meta`** saca fecha y lugar del título y de la descripción (que se
  descargaba y se tiraba). Solo vale lo que consta literalmente, y **el año del
  título manda sobre la descripción**: un vídeo de «sala Vértigo 1993» traía
  «12-09-2016» —cuándo lo subieron— y habría fechado el concierto veintitrés
  años tarde. Sin fecha ni sitio, el post no los menciona.
- **Descarta lo que no son ellos**: tributos (la web está llena: Pedrá, Milongas
  Extremas), ruedas de prensa, reacciones y vídeos de otros grupos. El descarte
  es duro, no una penalización: publicar una banda tributo como si fuera
  Extremoduro es el mismo fallo que confundir a dos personas.
- **`momentos`** clasifica cada tramo. El estribillo no está marcado en ningún
  sitio —Genius los traía y `ingest.py` los borra— pero un verso que se repite
  3+ veces en su canción lo es: 288 versos en 153 canciones. Y `no_speech_prob`,
  que Whisper devolvía y también se tiraba, distingue un solo de un silencio.
- **`clip_picker.candidatos_directo` invierte el criterio** del picker de
  entrevistas, que descarta lo que baja de 7 caracteres por segundo «porque ahí
  hay música»: en un concierto eso es justo el solo.

**REGLA DURA**: la transcripción de un directo sirve para ELEGIR el tramo,
JAMÁS para afirmar lo que se oye. Está garbleada por definición. Lo que el post
afirma sale de la letra de la BD, del catálogo y de los datos del concierto —
por eso el verso que viaja al texto es el de `lines`, no el que transcribió
Whisper, y por eso el kind `live_transcript` no tiene entrada en
`corpus_for_queries._ATRIBUCION`: la guarda que ya existía lo excluye solo de
cualquier cita.

**Quién habla** (`habla_el_protagonista`): en una entrevista, el tramo tiene que
ser del entrevistado. Tres señales gratis —es una pregunta, nombra al sujeto en
tercera persona, usa fórmulas de programa («nos ha dejado», «vamos a escuchar»)—
y un juez barato para lo dudoso. Ante la duda, NO: publicar al locutor es peor
que quedarse sin clip. El tramo que se propuso el 23-09 cae por la primera.

Y un texto corto casa con cualquier cosa: «¡Vamos Manolo!» se identificó como
verso a 0,80 cuando es Robe animando al público. Por eso el listón de parecido
sube cuanto más corto es el fragmento.

### Un estribillo es el que VUELVE, y el clip dura lo que dura

Dos clips rechazados por David el 23-09-2026, con su causa medida:

- **«El estribillo de "Por encima del bien y del mal"» no cantaba el
  estribillo.** Se marcaba como tal cualquier verso repetido 3+ veces sin mirar
  dónde, y en esa canción el más repetido («Todo lo que no está en ti», 4 veces)
  es la LÍNEA 0: sus apariciones caben en las seis primeras de 45. El gancho
  sonaba en 295-302, un segundo después de que el clip acabara. Ahora se mide la
  **dispersión** `(última - primera) / nº de líneas`, umbral 0,35: caen 83 de
  334 versos repetidos. **El criterio NO puede ser la posición**: «Luce la
  oscuridad» también abre su canción y sí es el estribillo (dispersión 0,94).
- **El clip se estiraba hasta 18 s rellenando** con lo que viniera detrás. Ahora
  es el BLOQUE —tramos seguidos del mismo tipo y canción— y dura lo que dure;
  solo se completa por debajo de 10 s y con la misma canción.
- De paso: las dos ventanas candidatas de aquel caso **empataban a 4,00 exacto**
  y ganó la peor por orden de aparición. Se construye un candidato por bloque y
  desempata la cobertura.

Y un vídeo que resultó ser **la portada del disco quieta con el audio encima**.
No se sabe por el título («GIRA 2012 | Robando Perchas en el Hotel»): de 45
conciertos catalogados solo 2 declaran ser audio. Se detecta con
`freezedetect=n=0.003:d=2` sobre el tramo que el daemon ya ha descargado —medido:
100 % congelado frente a 0 % en un directo real— y **no se veta**: puntúa por
debajo y el correo lo enseña marcado, que es lo que pidió David. Mirar el audio
no sirve: el audio SÍ es el del concierto.

Tampoco se propone dos veces la misma canción del mismo concierto: un estribillo
suena varias veces en un bolo y salían dos clips que en el feed se leen igual.

### Un solo se reconoce por lo que NO se transcribe

Auditoría del 20-11-2026 sobre los 28 clips publicados, cruzando lo que decía cada post
con lo que Whisper transcribió en su tramo:

- **"Sin voz" no es fiable por sí solo.** Es `no_speech_prob > 0,6`, y Whisper da ese
  número por ventana de audio. En "El solo de Nana cruel" (#524) y "El solo de Segundo
  movimiento" (#527) marcaba 0,66-0,75 mientras transcribía una línea distinta cada tres
  segundos: se cantaba. Dos o más líneas de letra distintas en el tramo
  (`momentos.lineas_con_letra`) → `dudoso`. Whisper en bucle ("para que vuelva" cinco
  veces) o "♪ ♪" sí son un solo.
- **Un solo sin canción justo antes no se propone.** Los cuatro que esperaban ese día
  llevaban por título el del vídeo de YouTube y por texto "el clip muestra un solo".
- **Un tramo instrumental no dice quién lo toca ni con qué**, ni lleva verso. Se publicó
  "Robe toca el solo", "ahí manda la guitarra" y el rótulo "¡Qué manos!". Lo sabe el
  redactor (`_contexto_de_directo`) y lo bloquea `gate_final.problemas_de_clip`.
- **Al correo solo va lo que se puede aprobar** (`notify_clips.repartir`). Un clip cuyo
  texto no pasa las guardas se descarta con su motivo; el que falló por algo técnico
  espera a mañana. Antes llegaban sin botón de publicar, y al día siguiente otra vez.

No se puede oír el audio desde aquí: todo esto sale de la transcripción.

### El rótulo del vídeo no es el título del post

Eran el mismo string (`solicitar` lo usaba para `instagram_queue.title` y para
`video_clips.subtitle`, que es lo que ve `drawtext`), y eso tenía dos
consecuencias: el texto quemado era un titular descriptivo que no engancha, y
**no cabía**. Medido con DejaVu Sans, que es la fuente que resuelve ffmpeg
cuando no se le pasa `fontfile`: «Robe, desde el escenario — La Cubierta,
Leganés, 09-10-1999» ocupa **1622 px** y el hueco útil son **1044** (el lienzo
menos el borde de la caja a cada lado). Como `drawtext` centra, se recortaba
**por los dos lados a la vez**.

Ahora hay campo propio (`video_clips.overlay`) y el rótulo son dos líneas con
jerarquía — dos `drawtext`, no un `\n`, porque un solo filtro las dibuja del
mismo tamaño:

    ¡Menuda locura!                                     ← gancho, ~62 px
    «Por encima del bien y del mal» · Barcelona · 2022  ← dato, ~38 px

Y el tamaño **se ajusta midiendo**: cada línea baja hasta entrar en los 1044 px,
y si ni al mínimo cabe se recorta por palabra, nunca por la mitad de una.

El gancho lo escribe el modelo, pero un rótulo **exclama, no informa**: se le
prohíben las cifras y los nombres propios (el dato va debajo), los emojis
—DejaVu Sans no los tiene y saldría una caja vacía— y las fórmulas de
`tono_guard`. Si falla, una lista de casa elegida por hash del clip, así que el
mismo tramo da siempre el mismo rótulo y re-montar no lo cambia.

En los clips de Robe hablando **no hay gancho**: solo el concierto. La
transcripción de un directo está garbleada y no se cita.

## La pregunta de cierre no es un adorno

Es lo ÚNICO que le pedimos a quien nos lee, y la ponía una plantilla **después**
del gate: `captions.build` añadía el gancho, la pregunta, el verso y el CTA
cuando `caption_guard` y `tono_guard` ya habían dicho que sí. Resultado medido:
**39 de los 309 captions** cerraban con «¿Cómo lo veis vosotros?» o «¿Qué os
parece?», dos fórmulas que el propio linter tenía vetadas.

Ahora la escribe `editorial` con el material delante y viaja en
`newsroom.texto_publicado`, así que la juzgan las mismas guardas que al resto.
Si no sale una que sea de ESTE post, sale vacía.

Tres cosas de criterio, que es donde está la chicha:

- **La frontera no es «pregunta sí o no».** La pregunta funciona — lo que
  sobraba eran las que valen para cualquier post. Las de plantilla ancladas
  («¿Y a ti, qué verso de «Pepe Botika» se te quedó dentro?») se quedan como
  respaldo de lo que no pasa por el redactor: un verso o una efeméride sin
  material no llaman al modelo. Las listas de `news` y `blog` están **vacías a
  propósito**: ahí una plantilla solo podía poner una fórmula.
- **A la pregunta NO se le exige `tiene_ancla`.** «¿Dónde estabas la primera vez
  que escuchaste esto?» no trae ni un año ni un nombre propio, y es de las que
  mejor funcionan. Exigirle un dato se llevaría por delante las buenas.
- **Anclar no basta: hay que variar.** Las dos primeras preguntas reales
  calcaban el ejemplo del prompt con el título cambiado. Eso repetido
  trescientas veces es un molde otra vez, por otro camino, así que al prompt se
  le dice que los ejemplos son la FORMA, no la frase.

`captions_moldes.QUESTIONS` y `tono_guard.PREGUNTAS_DE_MOLDE` viven en ficheros
distintos y podrían divergir —una dice qué se escribe y la otra qué se rechaza—:
un test recorre la primera contra la segunda.

Y una lección que ya va por la tercera vez: **el linter persigue sintagmas, no
palabras**. Vetada «huella imborrable», el modelo escribió «una marca
indeleble»; vetada «la esencia», escribió «su esencia pura». Si se persigue el
sustantivo, basta cambiar el sustantivo.

## Nada sale a Instagram sin pasar el gate final

El 08-11-2026 un seguidor corrigió en público un clip: «No es "La Carrera", sino
"Destrozares"». Al tirar del hilo salieron 14 posts con errores sobre 411: el
#487 y el #374 con las notas del selector en el caption («Tramo 45-57s… Motivos:…
Corte: pausa»), cuatro clips con esas notas parafraseadas («seis segmentos
seguidos sin voz»), cuatro posts con «el material disponible no confirma…», tres
clips con un verso de otra canción y un directo de Robe atribuido a Extremoduro.

Las causas, y lo que no hay que deshacer:

- **`summary` era a la vez notas internas y texto del post.** En los clips era
  entero notas, y cuatro caminos de respaldo lo publicaban. Ahora lo interno
  vive en `instagram_queue.notas_internas` (migración `iggate2026_01`), que leen
  el correo de aprobación, el panel y `_contexto_de_directo`, y **nunca** un
  redactor. `_topic_from_item` vacía el `summary` de cualquier clip.
- **Un clip no tiene «texto de siempre».** Si su redacción no pasa las guardas,
  `TextoRetenido`: se queda para que lo mire una persona. Antes se publicaba
  `texto_base`, que eran las notas.
- **`gate_final`** corre dentro de `newsroom.escribir` (el redactor reescribe con
  el motivo delante) y en `publisher.publish` **justo antes de Meta**, sobre el
  caption ya montado y el rótulo quemado del vídeo. En un clip comprueba además
  que quien toca es quien declara el vídeo y que todo título citado es la
  canción del clip o su disco. Es determinista y persigue **sintagmas**: con
  `re.I`, «TODO» tumbaba 70 posts buenos («todo el universo de Robe»); «error» y
  «no consta» son legítimos (#402, #408). Los captions reales, buenos y malos,
  están congelados en `app/tests/fixtures/gate_final_captions.json`.
- **Retener NO es `failed`.** El cortacircuitos cuenta los `failed` de items
  distintos como bloqueo de Meta: tres retenidos seguidos pararían la cola
  acusando a Meta. `_retener` pone `needs_human` y deja el estado, y
  `_publicable()` **excluye `needs_human`** (antes era solo una etiqueta y el
  goteo lo publicaba igual). Se libera con «Lo he revisado: que salga» en el
  panel, que vuelve a pasar el gate: revisar a mano no es saltarse la puerta.
- **Falla cerrado**: si no se puede leer el catálogo, el clip no sale.
- `notify_health` avisa de cada retenido **una vez** (los IDs van en la firma).

El gate es la red, no la solución: si el redactor recibe las notas, las
parafrasea, y ninguna regex caza todas las paráfrasis.

**Reintentar enseña a esquivar.** Dentro del redactor, un acierto del gate
corta sin segundo intento: al re-preparar el #424, cada reintento conservaba la
idea («este dato no consta») y cambiaba las palabras («material de casa» → «el
material sitúa» → «que consta aquí… no se especifica»). Y el prompt deja
devolver el comentario VACÍO: obligado a escribir sin nada que contar, el modelo
narraba lo que faltaba.

**El gate mira la forma, no la verdad.** En la cola re-preparada, el #424
afirmaba que Robe reconoció a Kabezabolo como influencia, y su lista de 1990
(fuente 769) no lo incluye. Lo dejó pasar `caption_guard`. Contrastar cada
afirmación con su pasaje del corpus sigue siendo obligatorio antes de reabrir
una cola.

### Una canción la nombra un bloque, no un segmento

El tramo del #504 (169-202 s, sin voz) heredaba la canción de `ultima_cancion`,
que la había fijado UN segmento: «No me queda», 11 caracteres, casó con «La
Carrera» a 0,91, justo después de seis tramos de «Destrozares» a 0,88-1,00.
Ahora (`momentos.clasificar`, tres pasadas):

- **Consenso**: un segmento nombra su canción solo si, en ±60 s, esa canción
  suma `CONSENSO` (3) tramos y es mayoría. Lo que no llega no nombra nada.
- **Sin voz no identifica**: el texto de un tramo con `no_speech_prob` alto es
  alucinación de Whisper.
- **Lo instrumental hereda del bloque aceptado ANTERIOR** (≤45 s). Si después
  no vuelve la canción, es su **final**, no un solo («El final de»).
- Voz que no casa con nada entre dos trozos de la misma canción es letra mal
  transcrita, no Robe hablando.
- Quién toca lo dice el vídeo (`gate_final.interprete_del_video`), nunca el
  autor de la canción.

Los segmentos reales de Vigo están en `app/tests/fixtures/vigo_2024_destrozares.json`.

**El correo de un clip enseña el texto exacto que se publicará.** `notify_clips`
lo escribe con `prepare` antes de mandar el correo y devuelve el item a
`proposed`. Como ya tiene media, `publish` no vuelve a preparar: sale el texto
aprobado, que vuelve a pasar el gate. Sin texto publicable no hay botón de
publicar, y el enlace de aprobar lo rechaza.

## Cambiar solo la imagen de un post de IG

El #662 (14-12-2026, documental «Robe, el buen guerrero») salió con la contraportada
de *Rock Transgresivo*: `album_cover.find` casaba por subcadena y el titular decía
«el poeta del rock transgresivo». Ahora un disco solo cuenta si se nombra con alguna
mayúscula y con palabras completas (`album_cover.nombra_disco`, la regla del enlazador).

Para arreglar una imagen ya no hay que «rehacer material» (que reescribe el texto): el
panel tiene «Cambiar la imagen» con una caja de indicaciones
(`POST /admin/instagram/queue/{id}/imagen` → `portada_manual`). En un carrusel solo la
diapositiva 0 lleva imagen, así que se repinta esa con el titular, la categoría y el
verso que guarda `prepare` en `instagram_queue.portada` (migración `igportada2026_01`;
lo preparado antes saca el titular de la primera línea del caption). Del texto solo
cambia el crédito 📷 del pie. Las indicaciones se leen por reglas, sin LLM: URL →
esa imagen (el resto es su crédito); «portada/contraportada/carátula/disco/álbum» +
título → portada del catálogo; «foto/retrato» + persona con ficha → la foto de su
ficha; lo demás, arte propio con esas indicaciones. Lo que no se puede cumplir se dice
y no se toca nada. `needs_human` no cambia: liberar sigue siendo «Lo he revisado».

**«Rehacer material» va en segundo plano y conserva esa imagen** (16-12-2026,
`instagram/rehacer.py`). Rehacer el #662 tardó ~8,6 min y Cloudflare corta a los 100 s;
además pintaba la portada desde cero y se llevaba la elegida a mano. Ahora
`POST …/prepare` (y el bloque) reserva el post con un `UPDATE` atómico
(`rehacer_desde`, caduca a los 20 min) y responde 202; el panel pregunta en
`GET …/rehacer`. Mientras dura, el goteo lo salta (`_publicable`) y el panel no deja
publicar, descartar, editar ni cambiar la imagen. Si no sale, rollback, material de antes
y post RETENIDO (`needs_human`), nunca `failed`: eso abriría el cortacircuitos de Meta. La
elección manual vive en `portada["manual"]` (el arte guarda su fondo en disco) y
`prepare` la mete en el topic antes de pintar; si ya no baja, sale la automática con
`rehacer_aviso`.

## Un post preparado no se entera de que has desplegado

`IMAGES_DIR` (`/tmp/robelyrics_instagram`) **no es efímero en producción**: está
montado como volumen docker (`robelyrics_ig-images`) y sobrevive a los
rebuilds. Verificado el 23-09-2026: ficheros de junio vivos en un contenedor
creado ese mismo día.

Por eso `_media_lista` da `True` para todo lo que se preparó alguna vez y
`publish` **no vuelve a llamar a `prepare`**: lo que sale al feed es el texto
que se escribió el día que se preparó el post, con el código de aquel día.
Desplegar una guarda nueva no toca lo que ya está en cola. Para que un item se
reescriba hay que borrarle sus filas de `instagram_queue_media` y vaciar
`caption`/`image_url`/`image_path`.

Antes de rehacer nada en bloque, **datar lo que hay**:
`instagram_queue_media.created_at` dice con qué código se escribió. Ojo al
comparar, que la BD guarda UTC y `git log` muestra hora local.

Y el texto que sale se puede MEDIR sin publicarlo: `tono_guard.moldes_en`
corre sobre el caption guardado, no hace falta adivinar si una cola «lleva las
mejoras». Así se vio que de 25 posts en cola solo uno traía molde.

### El goteo sale a horas fijas

Hasta el 09-11-2026 `publish_next` publicaba cuando pasaban 12 h desde el último
post, así que la hora la decidía la cadena (posts a las 01:45, a las 02:31) y las
efemérides (`publish_on`) vencían a las 00:00 UTC, la 01:00 en Madrid.

Ahora el goteo solo sale en las franjas de `IG_SLOTS` (13:30 y 20:30), un post por
franja y con `VENTANA_FRANJA_H` (3 h) para recuperar una pasada del cron perdida.
Las efemérides vencen en su día **a partir de la primera franja**. El carril de
vídeo sigue en su franja de tarde (`IG_VIDEO_DESDE_HORA`).

Medido antes de decidirlo, sobre 211 posts publicados desde el 01-08 y comparando
cada post con los de su mismo formato de esa semana: **ninguna franja rinde más
que otra** (índices de 0,86 a 1,16 con los márgenes solapados; la madrugada, 1,06).
Las horas fijas son por ritmo y para no publicar de madrugada, no porque rindan
más. `online_followers` de la API de Instagram devuelve vacío.

`due_pinned` sigue publicando **de una tacada todo lo vencido** con `publish_at`
(una caída larga del cron vuelca varios posts juntos al volver).

## Un botón que no puede funcionar no se ofrece

Llegaba «Una entrada para revisar», David pulsaba APROBAR, salía una pantalla
roja y **volvía a llegar el mismo correo**. Tres fallos encadenados, medidos en
producción el 24-09-2026 sobre el post #59 («La Dualidad de 'De Acero (En
Directo)'»):

- **El rechazo generaba el correo.** Cuando un gate retiene la pieza,
  `auto_publish_post` hace `return propose_for_review(db, post)`, y esa función
  trae `notify=True` por defecto: el propio bloqueo mandaba un correo idéntico en
  el acto. No había que esperar al cron. Ahora los tres returns pasan
  `notify=False` —la docstring de `auto_publish_post` ya decía «NO manda email»,
  eran el único punto que la contradecía— y nada queda en silencio, porque el
  digest de las 09:15 firma por IDs de la cola y avisa igual.
- **La pantalla mentía.** El texto estaba escrito a mano en `public.py` y en su
  gemelo de `admin.py`, y culpaba SIEMPRE al guard de citas. Medido: ese guard
  daba el post por bueno (7 citas, 0 bloqueantes, 0 a revisar) y quien lo frenaba
  era el gate de completitud. El motivo solo existía en el log, que en prod corre
  a `--log-level warning`. Ahora `PublishResult` lleva `blocked_by`/`reason`, los
  construye el gate que retiene —el `LyricVerdict` ya traía el verso y la canción,
  y se tiraba— y el 409 los enseña.
- **El botón no podía funcionar NUNCA.** Aprobar llama al tronco de publicación,
  que vuelve a encontrarse el mismo gate. Con `posts.review_blocked_at/_reason`
  (migración `revblock2026_01`) el correo marca la pieza, enseña el motivo y
  cambia «aprobar» por «corregir →», que lleva a su editor. **Sigue en la lista**:
  sacarla recrearía el embudo de piezas invisibles que blinda
  `test_review_email_queue.py`. Los campos se limpian al editar `body_md`, o
  describirían el texto de ayer.

**Y el gate de completitud se equivocaba.** Se dispara al contar ≥4 discos
citados, y los cuatro del #59 eran: `Deltoya` **sacado del slug de una URL**,
`Pedrá` **que ahí es una canción, no el disco**, y dos menciones legítimas de
contexto. Un análisis de UNA canción no recorre ninguna trayectoria — es justo lo
que el módulo declara no querer hacer. Tres reglas nuevas en `sensitive_topics`,
las tres con el texto delante:

- Las URLs se enmascaran antes de contar (`_sin_urls`, mismo criterio que
  `lyric_guard._mask_link_urls`, que existe desde que un slug falseaba la
  atribución de un verso).
- Un título que es disco Y canción («Pedrá», «Deltoya», «Agila») solo cuenta como
  disco si el texto lo presenta así: cursiva, «disco» delante o su año detrás.
- **La URL desambigua y está ahí**: `/extremoduro/deltoya` es el disco y
  `/extremoduro/deltoya/de-acero` una canción suya. Sin esta tercera regla se
  liberaba de más — un evergreen que repasa la obra enlazando cada disco dejaba de
  contar como recorrido. Medido sobre las 23 piezas: de 6 retenidas se pasa a 4, y
  las dos que salen son el #59 y un artículo sobre un solo disco cuya segunda
  mención era un slug. El post que motivó el gate sigue cayendo, con test propio.

**El guard de citas NO se tocó, a propósito.** Tiene un falso positivo latente
—si la canción atribuida no tiene letra, corta con `continue` sin llegar al
barrido del corpus— pero hoy es inalcanzable: **las 153 canciones tienen letra**.
No se afloja una guarda dura sin un caso real que lo respalde; queda anotado en el
código, con el arreglo escrito, para cuando el alta automática de discos cree una
canción vacía.

Al tocar esto: el test del bucle **no puede parchear `propose_for_review`** —es la
función por la que pasa el fallo—; el corte va en `send_email`, que es la frontera
real.

## Un estudio no es un post, y vive en código

`/estudios` (07-10-2026) son piezas de datos con su dataset, su documento de fuentes
y su propio componente React. **El registro va en código, no en la BD**, porque no
lo escribe el motor: `web/lib/estudios.ts` tiene los metadatos y
`api/app/services/estudios.py` lo que necesita el backend. **Hay que tocar las dos**,
y no se pueden unificar —los contextos de build son `./web` y `./api`, ninguno ve al
otro ni `data/`—, así que lo vigila el paso «estudios sincronizados» del CI
(`.github/scripts/check_estudios.py`), que compara slug, título y fecha. Un test de
pytest no sirve: dentro del contenedor se saltaría.

Dos caminos lo ignoraban **en silencio**, que es el patrón de siempre con lo que no
es una fila de la BD:

- **`guard_internal_links` desenlazaba** el enlace del post al estudio, porque
  resuelve cada ruta contra el catálogo. `ESTUDIO_SLUGS` lo arregla sin aflojar nada:
  un `/estudios/lo-que-sea` inventado sigue cayendo.
- **La newsletter no lo mandaba.** El digest se construye solo con filas de `posts`,
  y el correo manda título y excerpt, nunca el cuerpo, así que el enlace al estudio
  que vive dentro del post no llegaba a nadie. Ahora lleva bloque propio, usa el
  mismo criterio por suscriptor (`publicado > last_sent_at`) y **un estudio dispara
  envío por sí solo**. `dispatch_for_post` es código muerto; el único camino es el
  cron del domingo.

**Las marcas de los gráficos y el texto NO llevan el mismo granate.** Marcas:
`#a83a3a` + ocre `#b08a2a` (par validado, ΔE 15,2 en deutan sobre `#0d0b0a`). Texto
y enlaces: el `#e85050` del sitio, que se subió por contraste de etiquetas pequeñas.
Pintar las marcas con `#e85050` falla en deutan con **ΔE 2,8**: las dos series se
vuelven el mismo color. Re-validar antes de unificar.

El material de prensa está en `data/estudio/`: `PRESS_KIT.md`,
`OUTREACH_EXTREMADURA.md`, `prensa/` y `dataset/`. El `.gitignore` de esa carpeta es
una **lista blanca**: las salidas con dato de setlist.fm dentro no se versionan, y
los agregados por provincia **no se publican como fichero descargable** aunque sí se
muestren en la página — mostrarlos con atribución es la mitigación acordada,
empaquetarlos bajo CC BY es ir más lejos.

### El estudio también vive en las fichas

Las fichas de artista, lugar, disco y canción pintan su dato de directo («En directo»)
desde `web/components/estudio/datos-por-pagina.ts`, que **genera**
`api/scripts/pr/build_page_data.py` con el mismo casado que el estudio. No se edita a
mano y el dato **no entra en la BD**: si cambia el estudio, se regenera. El script se
niega a escribir si los toques no suman 3.295 / 2.286 o las sin registro no son 11.
Cada ficha enlaza al estudio una vez y solo si el estudio habla de ella, a su sección
(`#once`, `#mapa`, `#legado`…). Toques por canción en TODAS las fichas: decisión de
David (07-10-2026), sabiendo que va más allá de la mitigación de setlist.fm.

## Outreach: se manda desde hola@ por Resend, nunca con píxel

`api/scripts/pr/outreach.py` (`list` / `preview` / `send --yes [--at]` / `replies` /
`followups`) corre en el **host**, no en docker, con las credenciales de
`~/.config/correo-personal/`, que solo se usan desde este proyecto y Privado (lo vigila
un hook global). La verdad es `data/estudio/outreach.csv` (no versionado: emails de
terceros). Cada envío, con el OK de David.

Va por **Resend** y no por Brevo, medido: Brevo reescribe cualquier correo a HTML y le
mete un píxel de aperturas y un `List-Unsubscribe` por la API, por SMTP y con las
cabeceras `X-Mailin-Track` a 0. A una redacción se le escribe como una persona. Las dos
quedan con DKIM/DMARC del dominio (`resend._domainkey`, `brevo1/2._domainkey`) y los MX
del reenvío de hola@ (Cloudflare Email Routing) no se tocan.

Un correo de outreach **no afirma fuentes que no se usaron**: los conciertos salen de
setlist.fm; Wikipedia ES solo se cotejó con las giras de Robe y los blogs de fans de
`FUENTES_CONCIERTOS.md` están localizados pero no incorporados.

## El panel admin: se entiende o no sirve

El 19-10-2026 David no podía interpretar ninguna pantalla del admin: todo en mono
de 9-10px, mayúsculas con tracking, jerga del backend («YA LO CUBRE /x (FALTA
POSICIÓN) · CONFIANZA ALTA») y «rechazar» pesando lo mismo que «aplicar». La causa
era estructural: no había kit, cada página escribía sus clases a mano.

- **Kit**: `web/components/admin/ui.tsx` (primitivas sin hooks: valen en server y
  client) y `Term.tsx` (glosario accesible, cliente). **Vocabulario único**:
  `web/lib/admin/labels.ts` — todo estado, tipo o código del backend se nombra
  desde ahí. Una pantalla nueva usa el kit; no se escriben clases de botón a mano.
- **Cada tarjeta: qué es → qué propone el sistema y por qué → qué haces.** Lo
  técnico va plegado. Acciones en tres niveles distinguibles por FORMA (principal
  rellena, secundarias, peligrosas aparte). El mono solo para datos.
- **Fuente `font-ui` (Inter) solo en el árbol de admin**; NO se redefine `sans`
  (Preflight lo aplica a `<html>` de toda la web). InkCursor se apaga en admin.
- **`headline()` del reparto es una frase para quien decide** y la comparten panel
  y correo de propuestas. «Omitir» (`skip`) QUITA las búsquedas de la idea; no es
  «no hacer nada».
- **Portada `/biblioteca/admin`** con `GET /admin/summary`: COUNT en BD, nunca el
  largo de una lista con límite.
- Trampa medida dos veces: un componente definido DENTRO de un planner remonta en
  cada render y el textarea pierde el foco a cada tecla (le pasaba al caption de
  IG). Dentro del componente, funciones de render (`renderItem(it)`), no `<Item/>`.
- Fechas en componentes cliente: siempre `timeZone: "Europe/Madrid"` (SSR en UTC →
  error de hidratación).
- **La nota del editor jefe en una fusión es de la PÁGINA entera** (sobre 100, «pass»
  desde 70), con y sin el cambio. «18 → 28 (reject)» no rechaza el cambio: dice que la
  página sigue bajo 70. Un cambio entra si sube la nota, salvo objeción de hechos
  (`merge_deep.juzgar`). El panel enseña «✓ Entra / ✗ Descartado» por cambio, cruzando
  con `draft_notes.descartado`; nunca el veredicto crudo.
- Las propuestas de Instagram se abren como las de la cola (preview, texto,
  procedencia) y tienen su aprobar/descartar: «ábrelas una a una» exige poder abrirlas.
- Publicar/despublicar fichas SEO en bloque: proxy `seo/api/bulk` →
  `/admin/seo/bulk-publish|unpublish` (autorizado por David el 19-10-2026). Hace lo
  mismo que el botón de cada ficha y solo manda las que cambian de estado.

## El monitor de cambios: una foto al día de toda la web

Nada comparaba lo publicado de un día para otro, y el motor reescribe páginas solo
(fusiones, relinker, erratas). Desde el 26-10-2026 `scripts/seo/monitor_cambios.py`
(cron 06:45 UTC) fotografía cada URL del sitemap —status, cadena de redirecciones,
title, description, robots y `X-Robots-Tag`, canonical, headings, contenido, enlaces,
JSON-LD, Open Graph, hreflang— y la compara con la del día anterior
(`app/services/page_monitor.py`, puro y con tests). Se ve en `/biblioteca/admin/cambios`.

- **Severidad**: crítico (deja de dar 200, `noindex` nuevo, canonical a otra página,
  redirección a otra URL, sale del sitemap), importante (title, description, H1…),
  contenido y aviso. Lo crítico va con asunto propio en el correo.
- **Causa**: cada cambio se cruza con lo que hizo el sistema desde la pasada anterior
  (`content_revisions`, oportunidades aplicadas, posts publicados, fichas regeneradas).
  Sin causa es inesperado y va primero. **Un deploy no explica nada**: si cambia un title
  el día de un deploy, es inesperado; si no, el monitor no podría verificar justo lo que
  tiene que verificar (que pasar páginas a la BD no cambie nada).
- **Sin ruido**, medido: 0 cambios en las 386 URLs con dos pasadas seguidas. Los bloques
  que dependen de otras páginas (relacionados, menciones, vídeos) llevan
  `data-monitor="ignore"` en su componente; los listados (portada, hubs, /blog) se
  comparan solo por H1 e intro; y `VERSION_PARSER` hace que mejorar el propio monitor no
  dé «contenido cambiado» en todas las páginas (pasó al pasar el texto a bloques). Si
  cambia más de un 30 % de golpe, un solo correo resumen.
- **Modo sombra**: sin `MONITOR_CAMBIOS_CORREO=1` guarda y pinta, pero no manda correo.
  Primera semana así, para medir el ruido real, como con `CORPUS_AUTO_ENTRY`.

`docker-compose.yml` pasa al api una lista **explícita** de variables: no hay `env_file`.
Una variable nueva del `.env` no llega al contenedor si no se añade ahí. Le pasaba a
`CORPUS_AUTO_ENTRY`, que no se habría encendido nunca. Comprobar con
`docker exec robelyrics-api printenv X`.

## Enlazado interno: una ruta, un destino, y el cron es un punto fijo

`/personas/alen-ayerdi` llegó a enlazar **6 veces** a El Dromedario Records con el
mismo anchor (medido el 11-11-2026). El índice del corpus ponía los sellos en
`/grupos/`, el guard los reescribía a `/sellos/` relativo y `autolink_corpus`
comparaba URLs en crudo: no veía el enlace que ya había y enlazaba la siguiente
mención. Uno más por pasada.

- **Toda comparación de enlaces pasa por `link_policy.norm_path`** (sin dominio,
  query, fragmento ni barra final). Allí viven también `SITE_HOSTS` y, en un PR
  aparte, las reglas de David del 11-11 (1 por destino, 3 en el cuerpo, solo
  entidades relacionadas, anchors variados).
- **`relink_existing` valida y completa; ya no desnuda.** Desnudar y re-elegir
  cada domingo hacía bailar los enlaces con `link_stats` y perdía los que no eran
  una variante exacta del índice. `test_link_policy.py` exige punto fijo sobre el
  cuerpo real de Alén Ayerdi (`fixtures/alen_ayerdi_body.md`).
- En `upsert_seo_content` el autolinker corre **antes** del guard de enlaces.

**Las cuatro reglas de David (11-11-2026) viven en `link_policy`** y valen para
todo camino que enlace (autolinker, relinker, `merge_deep`, generadores):

- **1 por destino y página.** La garantía va AL SERVIR: `MarkdownArticle` recibe
  `yaEnlazados` (lo que pinta la plantilla) y pinta como texto lo que el cuerpo
  repita (`web/lib/enlazado.ts`). En el backend, `plantilla_de` es el espejo de esas
  plantillas (para taxonomías usa los MISMOS filtros de la API) y sirve para que el
  autolinker no gaste presupuesto en lo que luego sale como texto.
- **3 en el cuerpo** (`MAX_BODY_LINKS`): cuentan todas las rutas internas del cuerpo
  salvo las de la plantilla. Ningún llamador lleva tope propio; `merge_deep` cuenta
  la página entera (`ya_en_pagina`).
- **Relación, solo para temas y conceptos**, y nunca por aristas `mentions` (sería
  circular). Ahí el ruido son palabras comunes («lucha», «libertad»). Aplicada a
  más, quitaba enlaces que el texto respalda (Albert Pla → Extremoduro, Robe →
  Plasencia): el grafo es estructural y no sabe de sellos ni de lugares.
- **Navegación exenta:** las migas y anterior/siguiente (`TrackNav`) no cuentan
  para «1 por destino»; el autolinker tampoco rellena con las migas.
- **Anchors:** alias del índice + prefijo ya escrito («el disco *Agila*»); se elige el
  menos usado (`__anchors__` en `internal_link_stats.json`). Un nombre propio solo
  casa con alguna mayúscula («rock transgresivo» es el estilo, no el disco).

`scripts/seo/limpiar_enlaces.py` aplica todo eso a lo publicado en UNA pasada
revisada (recorta y rellena hasta 3, con `content_revisions`), y el relinker del
domingo queda en punto fijo. No borra lo que repite la plantilla (se pinta como
texto al servir) y el tope protege a los destinos poco enlazados.

## Datos estructurados: lo que se marca no se pierde

David (12-11-2026): «dejar este tema zanjado de una vez, ya que cada vez que miro, hay algo
que falla». Plan en `data/seo_plan_autoridad/PLAN_DATOS_ESTRUCTURADOS.md`. La fase 0 no
añade ninguna relación: pone la red debajo para que las fases siguientes no rompan nada.

El JSON-LD lo montan las páginas de Next **al servir**, así que se audita el HTML servido,
no la BD. `app/services/jsonld_audit.py` (puro) comprueba cuatro invariantes:

- **Contención**: la huella de cada página («sujeto · propiedad» y «sujeto · propiedad →
  @id») no pierde nada. No mira el valor de los literales, que ya vigila el monitor.
- **Sin `@id` colgantes**: todo `@id` interno citado está definido en la URL que implica.
- **Vocabulario**: contra el fichero OFICIAL de schema.org versionado en `data/schemaorg/`.
  El rango de una referencia a otra página (`track` → la canción) solo se ve cruzando
  páginas (`rangos_cruzados`): página a página no se puede saber.
- **Nombre y rayas** en el JSON-LD, que no pasa por el listener del ORM.

Lo que ya estaba mal el día de la línea base (226 fallos en 4 patrones) va declarado en
`data/jsonld_excepciones.yaml` con su motivo y la fase que lo arregla. Cuando una
excepción deja de cubrir algo, la auditoría lo dice y hay que quitarla.

- **Antes y después de desplegar algo que toque JSON-LD**: `python -m
  scripts.seo.audit_jsonld --linea-base ../data/jsonld/linea_base.json` (o `--base
  http://localhost:3001`). Sale con 1 si hay un fallo nuevo o una página pierde algo.
- **El monitor diario** guarda la huella en `page_snapshots.campos` y avisa
  (`jsonld_perdido`, `jsonld_fallo`, `jsonld_colgante`). Solo compara fotos que la traen,
  por eso no se subió `VERSION_PARSER`. Con `--limit` no mira colgantes.
- **Una pérdida buscada** (renombrar un `@id`, cambiar de tipo) se declara en las
  excepciones y se re-congela la línea base con `--escribir-linea-base`. La fixture del
  test es el mismo rastreo: regenerarlas juntas.

**Lo que schema.org admite y Google no** (20-11-2026). Search Console marcó vídeos sin
`uploadDate` o con la fecha sola, un evento sin `location` y portadas con ruta relativa,
y la auditoría no había visto nada: solo miraba el vocabulario. Ahora `jsonld_audit`
lleva las reglas `google` y `url_relativa`, y como `relations.validar` pasa por ellas, un
evento sin lugar ya no entra.

- **Todo el JSON-LD sale por `buildGraph`**, que lo sanea una vez: no emite un
  `VideoObject` sin fecha con hora y zona (el vídeo sigue en la página) y pone el dominio
  a las URLs relativas. No arreglarlo página a página.
- **La hora de subida es la de YouTube** (`related_videos.published_at`,
  `scripts/seo/backfill_video_dates.py`). Nunca una medianoche inventada.
- **Solo se declara una licencia CC que conste escrita** (`image_license`, calculada en
  la API), y **el `creditText` solo viaja con ella**. Google mete en "Metadatos de
  imagen" toda imagen con crédito y le reclama los cuatro campos de licencia; una
  portada, un cartel o una foto de prensa no pueden darlos. Su pie visible no cambia.
- **Ampliar un nodo literal no lo duplica**: su clave sale del contenido entero, así
  que `seed_relaciones` busca antes el mismo nodo (`_mismo_nodo`) y lo actualiza.

## Los músicos de Robe: respeto especial en cada publicación

Criterio de David (29-11 y 13-12-2026). A Los Robe hay que tenerlos de nuestro lado (el
post #574 de Mayéutica, corregido en público por la banda, enseñó lo fácil que es borrar
su mérito al resumir):

- **Se les da brillo siempre que el material lo respalde**: se nombra a quien toca, se
  reconocen sus arreglos, su sonido y sus directos. Son "Los Robe", nunca "banda de
  acompañamiento", y su obra no es de Extremoduro. Sin inventar méritos.
- **Sensibilidad con lo que les pueda molestar**: nada de morbo con la muerte o la salud
  de Robe, ni enfrentarlos con Extremoduro, ni polémicas suyas que el material no traiga.
- **No se promocionan tributos que cobran entrada.** La sección de bandas homenaje está
  aparcada. `app/services/tributos_de_pago.py` descarta la noticia que promociona un
  tributo con entrada (IG `topics._admisible`, blog `scrape_news` y
  `materialize_proposals`); si en el texto sale alguien de Los Robe o de Extremoduro, no
  es un tributo ajeno. Un "homenaje a Robe" sin dinero (una calle, una placa) no cae.
- La voz lo lleva en `voice._LOS_ROBE` (IG, blog y fichas; el consultorio no, porque ahí
  habla Robe).

## Decisiones que NO hay que reabrir

- Corpus solo Extremoduro + Robe (no Extrechinato ni Yacumamba).
- ~~Veto a prensa comercial~~ **LEVANTADO por David el 23-10-2026**: Mondo Sonoro, Efe Eme,
  Rockdelux y cualquier medio reputado entran al corpus como FONDO (se corroboran y no se nombran;
  lo vigila `source_guard`). En las noticias del blog nunca hubo veto.
- Reddit fuera del corpus (Responsible Builder Policy).
- Embeddings: OpenAI `text-embedding-3-large` (provider abstraído para futuro local).
- Reranker: GPT-4o-mini con structured outputs y citation obligatoria.
- Auth: tabla users + bcrypt directo (passlib falla con bcrypt 5.x).
- JWT con **PyJWT** (HS256), no python-jose: jose está abandonada y tenía una crítica
  sin parche (19-10-2026). `app/tests/test_auth_jwt.py` vigila que no se afloje.
- Dev workflow: Docker desde día 1, hot-reload con bind mounts.
- Repo personal: `DavidRuizSanchez/robelyrics`.

## Añadir un disco nuevo (cuando Robe publique)

A mano (un disco recién publicado no está aún en MusicBrainz; el alta automática del
consenso solo cubre huecos de catálogo antiguos):

1. Editar `data/discography.yaml` con `slug`, `title`, `year`, `kind: studio`.
2. `python -m scripts.seed_catalog` (idempotente, añade el album).
3. `python -m scripts.ingest --album-slug <slug>` (descarga letras).
4. `python -m scripts.embed_lyrics` (re-vectoriza incrementalmente).
5. `python -m scripts.match_youtube` y `python -m scripts.match_lrclib`.
6. Tras un fetch nuevo de fan-content: link_sources → distill --only-missing → vectorize_consensus → update_interpretations_payload.

## Referencias

- Plan maestro: `~/.claude/plans/quiero-crear-una-p-gina-drifting-koala.md`.
- Memoria del proyecto: `~/.claude/projects/-Users-david-ruiz/memory/project_robelyrics.md`.
- Pitfalls técnicos: `~/.claude/projects/-Users-david-ruiz/memory/project_robelyrics_gotchas.md`.
