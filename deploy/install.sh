#!/usr/bin/env bash
# Первичная установка сайта на чистый сервер Ubuntu 22.04 / 24.04.
#
# Запуск (от root, из папки, куда распакован сайт):
#   bash /opt/math-site/deploy/install.sh ваш-домен.ru ваша@почта.ru
#
# Что делает: ставит пакеты, создаёт системного пользователя mathsite,
# виртуальное окружение, файл .env с секретным ключом, службу systemd,
# nginx, бесплатный HTTPS-сертификат, файрвол и ежедневную резервную копию базы.
# Скрипт можно запускать повторно — он ничего не сломает.
set -euo pipefail

DOMAIN="${1:-}"
EMAIL="${2:-}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="mathsite"
SERVICE="math-site"

say()  { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }
fail() { printf '\n\033[1;31mОшибка: %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || fail "запустите скрипт от root (или через sudo)."
[ -n "$DOMAIN" ] && [ -n "$EMAIL" ] || fail "использование: bash deploy/install.sh ваш-домен.ru ваша@почта.ru"
[[ "$DOMAIN" =~ ^[a-z0-9.-]+\.[a-z]{2,}$ ]] || fail "домен «$DOMAIN» выглядит неправильно (пример: alina-fizmat.ru, без http:// и www)."
[ -f "$APP_DIR/wsgi.py" ] || fail "не найден $APP_DIR/wsgi.py — распакуйте сайт целиком."

say "Сайт будет установлен из $APP_DIR для домена $DOMAIN"

say "1/8 Установка пакетов"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip nginx certbot python3-certbot-nginx \
    ufw unattended-upgrades sqlite3 sudo

say "2/8 Системный пользователь $APP_USER (без входа в систему)"
if ! id "$APP_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
fi
mkdir -p "$APP_DIR/instance/backups" "$APP_DIR/app/static/uploads"

say "3/8 Виртуальное окружение и зависимости"
[ -d "$APP_DIR/.venv" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

say "4/8 Файл настроек .env"
if [ ! -f "$APP_DIR/.env" ]; then
    SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
    cat > "$APP_DIR/.env" <<EOF
SECRET_KEY=$SECRET
APP_TIMEZONE=Europe/Moscow
TRUSTED_PROXIES=1
SESSION_COOKIE_SECURE=0
EOF
    echo "Создан .env с новым секретным ключом."
else
    echo ".env уже есть — оставляю как есть."
    grep -q '^TRUSTED_PROXIES=' "$APP_DIR/.env" || echo 'TRUSTED_PROXIES=1' >> "$APP_DIR/.env"
fi

# Права: код читают все (nginx отдаёт статику), база и .env — только сайт
chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env"
chmod 750 "$APP_DIR/instance"
find "$APP_DIR/deploy" -name '*.sh' -exec chmod 750 {} +

say "5/8 Служба $SERVICE (gunicorn)"
sed "s#__APP_DIR__#$APP_DIR#g" "$APP_DIR/deploy/math-site.service.template" \
    > "/etc/systemd/system/$SERVICE.service"
systemctl daemon-reload
systemctl enable --now "$SERVICE"
systemctl restart "$SERVICE"
sleep 2
systemctl is-active --quiet "$SERVICE" || {
    journalctl -u "$SERVICE" -n 30 --no-pager
    fail "сайт не запустился, журнал выше."
}

say "6/8 nginx"
sed -e "s#__APP_DIR__#$APP_DIR#g" -e "s#__DOMAIN__#$DOMAIN#g" \
    "$APP_DIR/deploy/nginx.conf.template" > "/etc/nginx/sites-available/$SERVICE"
ln -sf "/etc/nginx/sites-available/$SERVICE" "/etc/nginx/sites-enabled/$SERVICE"
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

say "7/8 Файрвол и автообновления безопасности"
ufw allow OpenSSH >/dev/null
ufw allow 'Nginx Full' >/dev/null
ufw --force enable >/dev/null
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true
# Ежедневная резервная копия базы в 03:30
cat > "/etc/cron.d/$SERVICE-backup" <<EOF
30 3 * * * $APP_USER cd $APP_DIR && .venv/bin/flask --app wsgi backup-db >> $APP_DIR/instance/backup.log 2>&1
EOF
chmod 644 "/etc/cron.d/$SERVICE-backup"
ufw status | head -n 8

say "8/8 HTTPS-сертификат Let's Encrypt"
HTTPS_OK=0
if certbot --nginx --non-interactive --agree-tos -m "$EMAIL" --redirect \
        -d "$DOMAIN" -d "www.$DOMAIN"; then
    HTTPS_OK=1
elif certbot --nginx --non-interactive --agree-tos -m "$EMAIL" --redirect -d "$DOMAIN"; then
    HTTPS_OK=1
    echo "Сертификат получен только для $DOMAIN (для www.$DOMAIN нет DNS-записи)."
fi
if [ "$HTTPS_OK" -eq 1 ]; then
    sed -i 's/^SESSION_COOKIE_SECURE=.*/SESSION_COOKIE_SECURE=1/' "$APP_DIR/.env"
    systemctl restart "$SERVICE"
    URL="https://$DOMAIN"
else
    # Без HTTPS «защищённые» cookie не работают — вход сломался бы
    sed -i 's/^SESSION_COOKIE_SECURE=.*/SESSION_COOKIE_SECURE=0/' "$APP_DIR/.env"
    systemctl restart "$SERVICE"
    URL="http://$DOMAIN"
    cat <<EOF

Сертификат получить не удалось. Обычно причина — домен ещё не указывает на этот
сервер (DNS обновляется до суток). Сайт уже работает по $URL.
Когда DNS обновится, просто запустите этот скрипт ещё раз.
EOF
fi

# Учитель: создаём, если в базе его ещё нет
TEACHERS="$(cd "$APP_DIR" && runuser -u "$APP_USER" -- .venv/bin/python - <<'PY'
from app import create_app
from app.models import User
app = create_app()
with app.app_context():
    print(User.query.filter_by(role="teacher").count())
PY
)"
if [ "${TEACHERS##*$'\n'}" = "0" ]; then
    say "Создание аккаунта учителя (пароль — не короче 8 символов)"
    (cd "$APP_DIR" && runuser -u "$APP_USER" -- .venv/bin/flask --app wsgi create-teacher)
fi

say "Готово! Сайт: $URL"
cat <<EOF
Полезные команды:
  статус сайта:        systemctl status $SERVICE
  журнал ошибок:       journalctl -u $SERVICE -n 50
  перезапуск:          systemctl restart $SERVICE
  сменить пароль:      cd $APP_DIR && sudo -u $APP_USER .venv/bin/flask --app wsgi create-teacher
  резервная копия:     cd $APP_DIR && sudo -u $APP_USER .venv/bin/flask --app wsgi backup-db
EOF
