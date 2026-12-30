#!/usr/bin/env bash
# ./site.sh build     compila note e pagine in docs/, senza pubblicare
# ./site.sh preview   compila e apre l'anteprima sulla porta 8000, Ctrl+C la chiude
# ./site.sh publish   mostra le modifiche, chiede conferma e fa il push
set -euo pipefail
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
export PUID=${PUID:-$(id -u)} PGID=${PGID:-$(id -g)}

build() {
  mkdir -p docs
  docker compose run --rm --build build
}

case "${1:-}" in
  build)
    build
    echo "Compilato in docs/. Per pubblicare: ./site.sh publish"
    ;;
  preview)
    build
    # Ferma e rimuove il container comunque si esca, anche chiudendo il terminale
    trap 'docker compose rm -sf preview' EXIT
    docker compose up -d preview
    port=$(docker compose port preview 80)
    echo "Anteprima: http://$(hostname -I | cut -d' ' -f1):${port##*:}"
    echo "Premi Ctrl+C per chiuderla."
    docker wait website-preview > /dev/null
    ;;
  publish)
    git add -A docs site
    if git diff --cached --quiet; then
      echo "Niente da pubblicare."
      exit 0
    fi
    git --no-pager diff --cached --stat
    read -r -p "Pubblicare queste modifiche? [s/N] " answer
    if [ "$answer" != s ]; then
      git reset -q
      echo "Annullato."
      exit 0
    fi
    git commit -q -m "Update site $(date +%F)"
    git pull -q --rebase --autostash
    git push
    ;;
  *)
    sed -n '2,4s/^# //p' "$0"
    exit 1
    ;;
esac
