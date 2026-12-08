#!/usr/bin/env bash
# Vigila que Google saque del índice /biblioteca/* y /login (08-12-2026).
#
# Se quitaron del robots.txt para que Google leyera su noindex (PR #231). Cuando ya no
# quede ninguna indexada, David quiere volver a bloquearlas en robots.txt. Esto lo
# comprueba cada lunes con la URL Inspection API (el token de GSC vive en la Mac) y,
# al llegar a 0, manda el correo desde prod, avisa en la Mac y se desinstala.
#
# Instalar (lo que vive en Application Support no depende de la rama del repo):
#   D="$HOME/Library/Application Support/robelyrics/vigilar_biblioteca"; mkdir -p "$D"
#   cp infra/local/vigilar_biblioteca.sh api/scripts/seo/vigilar_biblioteca_desindexada.py \
#      data/biblioteca_desindexado/urls_indexadas_bloqueadas_2026-12-08.txt "$D/"
#   cp infra/local/com.robelyrics.vigilar-biblioteca.plist ~/Library/LaunchAgents/
#   launchctl load ~/Library/LaunchAgents/com.robelyrics.vigilar-biblioteca.plist
set -uo pipefail

REPO="${ROBELYRICS_REPO:-$HOME/Documents/Claude Code/RobeLyrics}"
D="$HOME/Library/Application Support/robelyrics/vigilar_biblioteca"
PLIST="$HOME/Library/LaunchAgents/com.robelyrics.vigilar-biblioteca.plist"
SCRIPT="$D/vigilar_biblioteca_desindexada.py"
LISTA="$D/urls_indexadas_bloqueadas_2026-12-08.txt"

avisar_mac() {
  osascript -e "display notification \"$1\" with title \"RobeLyrics · biblioteca\" sound name \"Glass\"" \
    >/dev/null 2>&1 || true
}

echo "[vigilar-biblioteca $(date -u +%F\ %H:%M)] inicio"
if [ -f "$D/HECHO" ]; then
  echo "ya avisado: me desinstalo"; launchctl unload "$PLIST" 2>/dev/null; rm -f "$PLIST"; exit 0
fi

cd "$D" || exit 1
SALIDA=$(PYTHONPATH="$REPO/api" arch -arm64 python3 "$SCRIPT" comprobar --lista "$LISTA" --out "$D/ultima.json") \
  || { avisar_mac "Falló la inspección en GSC. Si es invalid_grant: python -m scripts.seo.gsc_reauth"; exit 1; }
N=$(printf '%s\n' "$SALIDA" | sed -n 's/^QUEDAN \([0-9]*\)$/\1/p')
echo "$(date +%F) quedan ${N:-?}" >> "$D/historial.txt"
echo "quedan ${N:-?} indexadas"

if [ "${N:-x}" = "0" ]; then
  ssh robelyrics "mkdir -p /opt/robelyrics/data/biblioteca_desindexado" \
    && rsync -az "$D/ultima.json" robelyrics:/opt/robelyrics/data/biblioteca_desindexado/ultima.json \
    && ssh robelyrics "docker exec -i -w /app -e PYTHONPATH=/app robelyrics-api python - avisar --resumen /app/data/biblioteca_desindexado/ultima.json" < "$SCRIPT" \
    || { avisar_mac "Ya no queda ninguna indexada, pero el correo falló: volver a bloquear en robots.txt"; exit 1; }
  avisar_mac "La biblioteca ya está fuera de Google: toca volver a bloquearla en robots.txt"
  touch "$D/HECHO"
fi
echo "[vigilar-biblioteca] hecho"
