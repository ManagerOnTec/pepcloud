# ─────────────────────────────────────────────────────────────────────────────
# Dockerfile — PEP Cloud
#
# Build multi-stage otimizado para Cloud Run / DockerHub:
#   Stage 1 (builder): compila dependências Python
#   Stage 2 (runtime): imagem mínima de produção
#
# Uso local (Docker Compose usa target=builder):
#   docker build -t pepcloud .
#
# Uso produção (Cloud Run):
#   docker build --target runtime -t IMAGE_URL .
# ─────────────────────────────────────────────────────────────────────────────

# ── Stage 1: builder ──────────────────────────────────────────────────────────
FROM python:3.10-slim AS builder

# Evita bytecode .pyc e garante logs imediatos no stdout
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Desabilita cache do pip para reduzir tamanho
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Cloud Build às vezes demora para baixar pacotes grandes
    PIP_DEFAULT_TIMEOUT=120

WORKDIR /app

# Instala dependências de compilação (libpq-dev para psycopg2)
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        default-libmysqlclient-dev \
        pkg-config \
    && rm -rf /var/lib/apt/lists/*

# Copia apenas os arquivos de requirements para aproveitar o cache de camadas
COPY requirements.txt ./requirements.txt

# Instala dependências em /install para copiar no stage runtime
# (--no-compile: sem .pyc no stage, Python regenera no primeiro boot;
#  reduz ~10-15% do tamanho da imagem)
RUN pip install --prefix=/install --no-compile -r requirements.txt


# ── Stage 2: runtime ──────────────────────────────────────────────────────────
FROM python:3.10-slim AS runtime

# Variáveis de ambiente para produção
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Settings de produção por padrão
    DJANGO_SETTINGS_MODULE=pepcloud.settings \
    # Porta padrão do Cloud Run
    PORT=8080

WORKDIR /app

# Instala apenas a runtime lib do PostgreSQL (menor que o dev package)
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copia os pacotes Python já instalados pelo builder
COPY --from=builder /install /usr/local

# Cria usuário não-root por segurança (evita rodar como root no container)
RUN groupadd --system appuser && useradd --system --gid appuser appuser

# Copia o código fonte da aplicação
COPY --chown=appuser:appuser . .

# Coleta arquivos estáticos durante o build.
# Variáveis de e-mail com valores stub — collectstatic não usa SMTP,
# mas prod.py precisa ser importado sem UndefinedValueError.
# Executamos como root para garantir a escrita, depois ajustamos o dono.
RUN SECRET_KEY=build-only-not-used \
    FERNET_KEY=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA= \
    DEBUG=True \
    EMAIL_HOST=stub \
    EMAIL_PORT=587 \
    EMAIL_USE_TLS=True \
    EMAIL_USE_SSL=False \
    EMAIL_HOST_USER=stub@stub.com \
    EMAIL_HOST_PASSWORD=stub \
    DEFAULT_FROM_EMAIL=stub@stub.com \
    SERVER_EMAIL=stub@stub.com \
    python manage.py collectstatic --noinput && \
    chown -R appuser:appuser /app/staticfiles

# Torna o entrypoint executável
RUN chmod +x scripts/entrypoint.sh

USER appuser

# Documenta a porta exposta (Cloud Run usa a variável PORT)
EXPOSE 8080

# Ponto de entrada: aplica migrações e inicia Gunicorn
ENTRYPOINT ["sh", "scripts/entrypoint.sh"]