#!/usr/bin/env bash
# Обновление сайта новой версией кода. База, .env и загруженные картинки сохраняются.
#
# Запуск (от root):
#   bash /opt/math-site/deploy/update.sh /root/math-site.tar.gz
set -euo pipefail

ARCHIVE="${1:-/root/math-site.tar.gz}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="mathsite"
SERVICE="math-site"

say()  { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mОшибка: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "запустите скрипт от root (или через sudo)."
[ -f "$ARCHIVE" ] || fail "архив $ARCHIVE не найден. Загрузите его командой scp (см. deploy/DEPLOY.md)."

say "1/4 Резервная копия базы перед обновлением"
(cd "$APP_DIR" && runuser -u "$APP_USER" -- .venv/bin/flask --app wsgi backup-db)

say "2/4 Распаковка новой версии"
# База (instance/) и .env в архив обновления не входят, поэтому не перезапишутся
tar -xzf "$ARCHIVE" -C "$APP_DIR" --exclude='instance' --exclude='.env'
find "$APP_DIR" -name '*.sh' -exec sed -i 's/\r$//' {} +
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env"

say "3/4 Зависимости"
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

say "4/4 Перезапуск"
systemctl restart "$SERVICE"
sleep 2
if systemctl is-active --quiet "$SERVICE"; then
    say "Готово, сайт обновлён."
else
    journalctl -u "$SERVICE" -n 30 --no-pager
    fail "сайт не запустился после обновления, журнал выше. Резервная копия базы — в $APP_DIR/instance/backups."
fi
