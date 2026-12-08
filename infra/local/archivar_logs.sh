#!/usr/bin/env bash
# Archivo en la Mac de los logs de acceso de Caddy (02-12-2026).
#
# En prod, Caddy rota a medianoche UTC y guarda 30 días (/opt/caddy/data,
# roll_keep_for 720h). Este job, lanzado por launchd cada día:
#   1. trae los ficheros rotados que falten (bruto, con IPs completas);
#   2. hace de cada uno una copia anónima (IPs truncadas, sin cookies), que es la
#      que se guarda para siempre;
#   3. borra el bruto de más de 30 días, como dice la política de privacidad, y
#      solo si ya tiene su copia anónima.
# Si la Mac pasa días dormida no se pierde nada mientras sean menos de 30.
set -uo pipefail

# Todo FUERA de ~/Documents: lanzado por launchd, macOS (TCC) no deja leer ahí.
BASE="$HOME/Library/Application Support/robelyrics"
DIR="$BASE/logs"
BRUTO="$DIR/bruto"
ANONIMO="$DIR/anonimo"
AYUDANTE="$BASE/anonimizar_logs.py"
LOCKDIR="/tmp/robelyrics_archivar_logs.lock"
DIAS_BRUTO=30

if ! mkdir "$LOCKDIR" 2>/dev/null; then
  if [ -n "$(find "$LOCKDIR" -maxdepth 0 -mmin +120 2>/dev/null)" ]; then
    rmdir "$LOCKDIR"; mkdir "$LOCKDIR"
  else
    echo "otra pasada en curso"; exit 0
  fi
fi
trap 'rmdir "$LOCKDIR" 2>/dev/null || true' EXIT INT TERM

avisar() {
  echo "[archivar-logs] AVISO: $1"
  osascript -e "display notification \"$1\" with title \"RobeLyrics · logs\" sound name \"Basso\"" \
    >/dev/null 2>&1 || true
}

mkdir -p "$BRUTO" "$ANONIMO"
chmod 700 "$DIR" "$BRUTO"
echo "[archivar-logs $(date -u +%F\ %H:%M)] inicio"

# 1. Qué hay rotado en prod.
REMOTOS=$(ssh robelyrics "docker exec caddy sh -c 'ls /data'" 2>/dev/null \
  | grep -E '^access-entreinteriores-.*\.log\.gz$') \
  || { avisar "No se pudo listar los logs de prod"; exit 1; }

NUEVOS=0
for f in $REMOTOS; do
  [ -s "$BRUTO/$f" ] && continue
  if ssh robelyrics "docker exec caddy cat /data/$f" > "$BRUTO/$f.tmp" \
     && gzip -t "$BRUTO/$f.tmp" 2>/dev/null; then
    mv "$BRUTO/$f.tmp" "$BRUTO/$f"; chmod 600 "$BRUTO/$f"; NUEVOS=$((NUEVOS + 1))
    # La edad del paso 3 cuenta desde que Caddy lo rotó (va en el nombre), no
    # desde que llegó a la Mac: si no, un fichero bajado tarde viviría de más.
    TS=$(printf '%s' "$f" | sed -nE 's/.*-([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2})-([0-9]{2})-([0-9]{2}).*/\1\2\3\4\5.\6/p')
    [ -n "$TS" ] && touch -t "$TS" "$BRUTO/$f"
  else
    rm -f "$BRUTO/$f.tmp"; avisar "No se pudo traer $f"
  fi
done
echo "traídos: $NUEVOS"

# 2. Copia anónima de lo que aún no la tenga.
for g in "$BRUTO"/*.log.gz; do
  [ -e "$g" ] || continue
  a="$ANONIMO/$(basename "$g" .log.gz).jsonl.gz"
  [ -s "$a" ] && continue
  arch -arm64 python3 "$AYUDANTE" "$g" "$a" || avisar "No se pudo anonimizar $(basename "$g")"
done

# 3. El bruto de más de 30 días se borra, pero solo con su copia anónima hecha.
find "$BRUTO" -name '*.log.gz' -mtime +"$DIAS_BRUTO" | while read -r g; do
  a="$ANONIMO/$(basename "$g" .log.gz).jsonl.gz"
  if [ -s "$a" ]; then rm -f "$g"; echo "borrado (más de $DIAS_BRUTO días): $(basename "$g")"; fi
done

# 4. Search Console por página y día (F3): la Mac lo baja (el token vive aquí) y prod lo
#    carga en gsc_page_daily para cruzarlo con el rastreo. Suave: si prod aún no tiene el
#    código, se salta sin tocar lo anterior.
REPO="${ROBELYRICS_REPO:-$HOME/Documents/Claude Code/RobeLyrics}"
DC='docker compose -f docker-compose.yml -f docker-compose.prod.yml'
if ssh robelyrics "test -f /opt/robelyrics/api/scripts/accesos/gsc_diario.py" 2>/dev/null; then
  if PYTHONPATH="$REPO/api" arch -arm64 python3 -m scripts.accesos.gsc_diario descargar \
       --dias 10 --out "$DIR/gsc_page_daily.json"; then
    ssh robelyrics "mkdir -p /opt/robelyrics/data/accesos" \
      && rsync -az "$DIR/gsc_page_daily.json" robelyrics:/opt/robelyrics/data/accesos/ \
      && ssh robelyrics "cd /opt/robelyrics && $DC exec -T api python -m scripts.accesos.gsc_diario cargar --fichero /app/data/accesos/gsc_page_daily.json" \
      || avisar "No se pudo cargar GSC en prod"
  else
    avisar "GSC no devolvió datos. Si es invalid_grant: python -m scripts.seo.gsc_reauth"
  fi
fi

# 5. GA4 por página de entrada, día y fuente: mismo token y mismo camino que GSC.
if ssh robelyrics "test -f /opt/robelyrics/api/scripts/accesos/ga4_diario.py" 2>/dev/null; then
  if PYTHONPATH="$REPO/api" arch -arm64 python3 -m scripts.accesos.ga4_diario descargar \
       --dias 10 --out "$DIR/ga4_page_daily.json"; then
    ssh robelyrics "mkdir -p /opt/robelyrics/data/accesos" \
      && rsync -az "$DIR/ga4_page_daily.json" robelyrics:/opt/robelyrics/data/accesos/ \
      && ssh robelyrics "cd /opt/robelyrics && $DC exec -T api python -m scripts.accesos.ga4_diario cargar --fichero /app/data/accesos/ga4_page_daily.json" \
      || avisar "No se pudo cargar GA4 en prod"
  else
    avisar "GA4 no devolvió datos. Si es invalid_grant: python -m scripts.seo.gsc_reauth"
  fi
fi

echo "[archivar-logs] hecho: $(ls "$BRUTO" | wc -l | tr -d ' ') brutos, $(ls "$ANONIMO" | wc -l | tr -d ' ') anónimos"
