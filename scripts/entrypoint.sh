#!/bin/sh
# ─────────────────────────────────────────────────────────────────────────────
# Entrypoint do container Django — PEP Cloud (Cloud Run / Docker Compose)
#
# Executado ao iniciar o container. Responsável por:
#   1. Aguardar o banco ficar disponível (retry com limite — falha real
#      de credencial NÃO é mascarada)
#   2. Aplicar migrações pendentes
#   3. Criar superadmin inicial (mantido — troque a senha no 1º acesso;
#      desativável com CREATE_SUPERUSER=0 no Cloud Run)
#   4. Iniciar Gunicorn (produção) ou runserver (via override no compose)
# ─────────────────────────────────────────────────────────────────────────────

# Falha imediatamente se qualquer comando retornar erro
set -e

echo "==> Aguardando banco de dados ficar disponível..."
# Retry com limite: 90 tentativas × 2s = 180s. Diferente de "|| true",
# uma falha REAL de credencial/redes não é mascarada — o container morre
# com mensagem clara em vez de o migrate quebrar depois.
i=0
CHECK_LOG=/tmp/db-check.log
until python manage.py check --database default >"$CHECK_LOG" 2>&1; do
    i=$((i + 1))
    if [ "$i" -ge 90 ]; then
        cat "$CHECK_LOG" >&2
        echo "ERRO: banco de dados não ficou disponível em 180s." >&2
        exit 1
    fi
    sleep 2
done
echo "==> Banco OK."

echo "==> Aplicando migrações..."
python manage.py migrate --noinput

# echo "==> Coletando arquivos estáticos..."
# python manage.py collectstatic --noinput --clear
# (collectstatic roda no BUILD do Dockerfile — estáticos já vêm na imagem)

echo "==> Criando superadmin inicial (se não existir)..."
# Mantido conforme combinado: você troca a senha no primeiro acesso.
# Para desativar no Cloud Run: variável CREATE_SUPERUSER=0.
if [ "${CREATE_SUPERUSER:-1}" = "1" ]; then
    python manage.py shell -c "
from django.contrib.auth import get_user_model
import os
User = get_user_model()
username = os.environ.get('DJANGO_SUPERUSER_USERNAME', 'admin')
email = os.environ.get('DJANGO_SUPERUSER_EMAIL', 'admin@pepcloud.com.br')
password = os.environ.get('DJANGO_SUPERUSER_PASSWORD', 'admin')
if not User.objects.filter(username=username).exists():
    User.objects.create_superuser(username=username, email=email, password=password)
    print(f'Superadmin criado: {username}')
else:
    print(f'Superadmin já existe: {username}')
"
fi

echo "==> Iniciando Gunicorn na porta ${PORT:-8080}..."
exec gunicorn pepcloud.wsgi:application \
    --bind "0.0.0.0:${PORT:-8080}" \
    --workers "${GUNICORN_WORKERS:-2}" \
    --threads "${GUNICORN_THREADS:-4}" \
    --worker-class gthread \
    --worker-tmp-dir /dev/shm \
    --timeout 120 \
    --graceful-timeout 30 \
    --max-requests "${GUNICORN_MAX_REQUESTS:-1000}" \
    --max-requests-jitter 100 \
    --keep-alive 5 \
    --log-level info \
    --access-logfile - \
    --error-logfile -
