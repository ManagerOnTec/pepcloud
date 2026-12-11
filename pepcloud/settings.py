from django.contrib.messages import constants
from pathlib import Path
import os
import dj_database_url
from decouple import config, Csv

from datetime import timedelta
from google.oauth2 import service_account
import base64
import json
import logging
import logging.config
from dotenv import load_dotenv  # Biblioteca para ler o .env


# --- CONFIGURAÇÃO PARA GCP E PROXY ---
CSRF_TRUSTED_ORIGINS = [
    f"https://{host}" for host in config("ALLOWED_HOSTS", default="", cast=Csv())
]
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

BASE_DIR = Path(__file__).resolve().parent.parent

# --- SEGURANÇA ---
SECRET_KEY = config('SECRET_KEY')
FERNET_KEY = config('FERNET_KEY').encode('utf-8')

DEBUG = config('DEBUG', default=False, cast=bool)

ALLOWED_HOSTS = config(
    "ALLOWED_HOSTS",
    default="",
    cast=lambda v: [s.strip() for s in v.split(",") if s]
)

# ==========================================================
# LOGGING
# ==========================================================

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {'class': 'logging.StreamHandler'},
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': config('DJANGO_LOG_LEVEL', default='INFO'),
            'propagate': False,
        },
        'django.request': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.server': {
            'handlers': ['console'],
            'level': 'INFO',
            'propagate': False,
        },
        'django.utils.autoreload': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
        'watchdog.observers': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
},
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
}


SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_CACHE_ALIAS = "default"
SESSION_COOKIE_AGE = config('SESSION_COOKIE_AGE_SECONDS', default=3600, cast=int)
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_SAVE_EVERY_REQUEST = False  # Geralmente False é melhor para performance

# ==========================================================
# INSTALLED APPS
# ==========================================================

INSTALLED_APPS = [
    ## 'jazzmin',
    'django.contrib.admin',
    'admin_cadastros.templatetags',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'storages',
    'multiupload',
    'crispy_forms',
    'django_select2',
    'smart_selects',
    'contas',
    'admin_relatorios',
    'admin_cadastros',
    'admin_evolucoes',
    'admin_cadastros_assistenciais',
    'atendimentos',
    'admin_faturas',
    'widget_tweaks',
    'prontuarios',
    'django_filters',
    'admin_sae',
    'admin_estoques',
    'admin_prescricoes',
    # Módulo único 'Administração do Sistema' (consolida admin_automacoes,
    # admin_logs e admin_parametros; tabelas preservadas).
    'administracao_sistema',
    'admin_adep',
    'admin_perdas_ganhos',
    'admin_plano_cuidados',
    'admin_sinais_vitais',
    'admin_psicoterapia',
    'admin_diagnosticos',
    'admin_exames',
    'agenda_pacientes',
    'admin_passagem_plantao',
    'admin_cadastros_financeiros',
    'admin_pagamentos',
    'admin_financeiro',
    'admin_tesouraria',
    'gestao_tarefas_documentos',
    'gestao_pessoas',
    'gestao_leitos',
    'oficios',
    'orcamentos',
    'atas',
    'tinymce',
    'documentos_legais',
    'gerador_relatorios',
]



TINYMCE_DEFAULT_CONFIG = {
    'plugins': False,
    'toolbar': False,
    'menubar': False,  # Remove menu superior
    'statusbar': False,  # Remove barra de status
    'height': '300px',
    'contextmenu': False,  # Desativa menu de contexto (botão direito)
    'styleselect': False,
}


CRISPY_TEMPLATE_PACK = 'bootstrap4'


# ==========================================================
# MIDDLEWARE
# ==========================================================

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'pepcloud.error_handling.DatabaseResilienceMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'pepcloud.middlewares.RegistroAcessoMiddleware',
    'administracao_sistema.middleware.ConfiguracaoSessaoMiddleware',
    'pepcloud.middlewares.LimitUserLoginsMiddleware',
    # FILTROS DO ADMIN PERSISTENTES NA SESSÃO: qualquer filtro aplicado numa
    # listagem do admin volta ao reabrir a tela; só sai pelo botão
    # "✕ Limpar Todos os Filtros" (limpar_filtros=1), com mensagem clara.
    'pepcloud.admin_filters_middleware.AdminFiltrosSessaoMiddleware',
    # O aviso amarelo de "sem estabelecimento na sessão" NÃO é mais mensagem
    # (duplicava na primeira tela e sumia nas demais): agora é um banner
    # renderizado em templates/admin/base_site.html → aviso_sem_estabelecimento.html.
]


ROOT_URLCONF = 'pepcloud.urls'

WSGI_APPLICATION = 'pepcloud.wsgi.application'


# ==========================================================
# DATABASE (SQLite local ou PostgreSQL Neon)
# ==========================================================

USE_SQLITE = config("USE_SQLITE", default=DEBUG, cast=bool)

if USE_SQLITE:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    # O dj_database_url lê a string postgresql:// e configura tudo sozinho
    DATABASES = {
        'default': dj_database_url.config(
            default=config('DATABASE_URL'),
            conn_max_age=600,
            ssl_require=True
        )
    }
    DATABASES['default'].setdefault('OPTIONS', {})['connect_timeout'] = config(
        'DATABASE_CONNECT_TIMEOUT_SECONDS', default=5, cast=int)
    DATABASES['default']['CONN_HEALTH_CHECKS'] = True


    # DATABASES["default"]["PORT"] = DATABASES["default"]["PORT"] or "5432"

    # Alternativa: conexão PostgreSQL por variáveis separadas (sem DATABASE_URL).
    # DATABASES = {
    #     "default": {
    #         "ENGINE": "django.db.backends.postgresql",
    #         "NAME": config("DB_NAME"),
    #         "USER": config("DB_USER"),
    #         "PASSWORD": config("DB_PASSWORD"),
    #         "HOST": config("DB_HOST"),
    #         "PORT": config("DB_PORT", default="5432"),
    #         "OPTIONS": {
    #             "sslmode": config("DB_SSLMODE", default="require"),
    #         },
    #     }
    # }

DATABASE_CIRCUIT_BREAKER_THRESHOLD = config(
    'DATABASE_CIRCUIT_BREAKER_THRESHOLD', default=3, cast=int)
DATABASE_CIRCUIT_BREAKER_RETRY_SECONDS = config(
    'DATABASE_CIRCUIT_BREAKER_RETRY_SECONDS', default=5, cast=int)
DATABASE_CIRCUIT_BREAKER_MAX_RETRY_SECONDS = config(
    'DATABASE_CIRCUIT_BREAKER_MAX_RETRY_SECONDS', default=60, cast=int)


# ==========================================================
# STATIC E MEDIA (IGUAL AO PROJETO 1)
# ==========================================================
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

STATIC_URL = '/static/'


STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static')
]


STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'


if not DEBUG:
    GS_PROJECT_ID = config('GS_PROJECT_ID')
    GS_BUCKET_NAME = config('GS_BUCKET_NAME')
    GS_EXPIRATION = timedelta(minutes=30)

    GS_QUERYSTRING_AUTH = True
    GS_DEFAULT_ACL = None

    GS_BLOB_SIGNING_SERVICE_ACCOUNT = config('GS_BLOB_SIGNING_SERVICE_ACCOUNT', default=None)

    DEFAULT_FILE_STORAGE = 'pepcloud.storage_backends.PrivateMediaStorage'

    MEDIA_URL = f'https://storage.googleapis.com/{GS_BUCKET_NAME}/media/'

    if config('GCP_SERVICE_ACCOUNT_JSON_BASE64', default=None):
        service_account_info = json.loads(
            base64.b64decode(
                config('GCP_SERVICE_ACCOUNT_JSON_BASE64')
            ).decode('utf-8')
        )
        GS_CREDENTIALS = service_account.Credentials.from_service_account_info(
            service_account_info
        )
else:
    MEDIA_URL = '/media/'


# ==========================================================
# TEMPLATES
# ==========================================================

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                # Banner "sem estabelecimento na sessão" do admin
                # (templates/admin/base_site.html).
                'pepcloud.middlewares.aviso_sem',
                # Estabelecimento da sessão em TODAS as telas (menul/base)
                'pepcloud.middlewares.estabelecimento_sessao',
            ],
        },
    },
]

# ==========================================================
# INTERNACIONALIZAÇÃO
# ==========================================================

LANGUAGE_CODE = 'pt-br'
TIME_ZONE = 'America/Sao_Paulo'
USE_I18N = True
USE_TZ = True


DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# ==========================================================
# LIMITES DE UPLOAD
# ==========================================================
# As fotos de validação (responsável e documento) são enviadas como data URL
# base64 dentro do corpo do POST, o que infla o tamanho em ~33%. O padrão do
# Django (2,5 MB) é baixo demais e provocava RequestDataTooBig. Aumentamos os
# limites para acomodar as duas capturas de webcam sem rejeitar o formulário.
DATA_UPLOAD_MAX_MEMORY_SIZE = int(config('DATA_UPLOAD_MAX_MEMORY_SIZE', default=25 * 1024 * 1024))
FILE_UPLOAD_MAX_MEMORY_SIZE = int(config('FILE_UPLOAD_MAX_MEMORY_SIZE', default=25 * 1024 * 1024))
DATA_UPLOAD_MAX_NUMBER_FIELDS = int(config('DATA_UPLOAD_MAX_NUMBER_FIELDS', default=2000))


LOGIN_REDIRECT_URL = '/login/'
LOGIN_URL = '/login/'
LOGOUT_REDIRECT_URL = '/logout/'

# ==========================================================
# CAPTCHA DO LOGIN (contas/captcha.py)
# ==========================================================
CAPTCHA_TTL_SECONDS = config('CAPTCHA_TTL_SECONDS', default=300, cast=int)
CAPTCHA_MAX_ATTEMPTS = config('CAPTCHA_MAX_ATTEMPTS', default=5, cast=int)
CAPTCHA_CHALLENGES_PER_MIN = config('CAPTCHA_CHALLENGES_PER_MIN', default=20, cast=int)
CAPTCHA_FAILS_LIMIT = config('CAPTCHA_FAILS_LIMIT', default=8, cast=int)
CAPTCHA_FAILS_WINDOW_SECONDS = config('CAPTCHA_FAILS_WINDOW_SECONDS', default=600, cast=int)
CAPTCHA_BLOCK_SECONDS = config('CAPTCHA_BLOCK_SECONDS', default=600, cast=int)

DATE_INPUT_FORMATS = ['%d/%m/%Y']
DATETIME_INPUT_FORMATS = ['%d/%m/%Y %H:%M:%S']
TIME_INPUT_FORMATS = ['%H:%M:%S']

DATE_INPUT_FORMAT = 'd/m/Y'
DATETIME_INPUT_FORMAT = 'd/m/Y H:i:s'
TIME_INPUT_FORMAT = 'H:i:s'

DATE_FORMAT = 'd/m/Y'
DATETIME_FORMAT = 'd/m/Y H:i:s'
TIME_FORMAT = 'H:i:s'


USE_DJANGO_JQUERY = True


JAZZMIN_UI_TWEAKS = {
    "navbar_small_text": True,
    "footer_small_text": False,
    "body_small_text": False,
    "brand_small_text": True,
    "brand_colour": "navbar-primary",
    "accent": "accent-navy",
    "navbar": "navbar-dark navbar-light",
    "no_navbar_border": True,
    "navbar_fixed": True,
    "layout_boxed": False,
    "footer_fixed": False,
    "sidebar_fixed": True,
    "sidebar": "sidebar-dark-primary",
    "sidebar_nav_small_text": False,
    "sidebar_disable_expand": False,
    "sidebar_nav_child_indent": False,
    "sidebar_nav_compact_style": False,
    "sidebar_nav_legacy_style": False,
    "sidebar_nav_flat_style": True,
    "theme": "minty",
    "dark_mode_theme": None,
    "button_classes": {
        "primary": "btn-outline-primary",
        "secondary": "btn-outline-secondary",
        "info": "btn-outline-info",
        "warning": "btn-outline-warning",
        "danger": "btn-outline-danger",
        "success": "btn-success"
    },
    "actions_sticky_top": True,

}

JAZZMIN_SETTINGS = {
    "show_footer": False,
    "show_ui_builder": False,  # Customizar admin jazzmin
    "custom_css": "css/jazz.css",
    "user_avatar": None,
    "topmenu_links": [        # Urls de nome
        {"name": "Home", "url": "select_estabelecimento",
            "permissions": ["auth.view_user"]},
        {"name": "Encerrar sessao", "url": "logout",
            "permissions": ["auth.view_user"]},

    ],
}

JAZZMIN_DASHBOARDS = {
    "main": {
        "widgets": [
            {
                "type": "list",
                "position": [0, 0],
                "columns": ["name", "created"],
                "order": "-created",
                "limit": 15,  # Adjust this value to the number of items you want to show
            },],
    },
}


# Cores das mensagens (AGENTS.md, item 6): o `messagelist` do Django usa
# `message.tags` como classe do <li>. Sucesso → verde, alerta → amarelo,
# perigo → vermelho. As duas classes (bootstrap e django) são emitidas juntas
# para o CSS do admin (admin_layout_toggles.css, seção 7) e o de páginas
# públicas pintarem igual.
#
# `alert-danger` vai JUNTO de `error`: sem a classe do Django, o
# `ul.messagelist li` ficava sem a cor vermelha no admin.
MESSAGE_TAGS = {
    constants.ERROR: 'error alert-danger',
    constants.WARNING: 'warning alert-warning',
    constants.DEBUG: 'debug alert-info',
    constants.SUCCESS: 'success alert-success',
    constants.INFO: 'info alert-info',
}

MSG_ADD = 'Adicionado com sucesso!'
MSG_EDIT = 'Atualizado com sucesso!'
MSG_DELETE = 'Excluido com sucesso!'
MSG_ERROR = 'Erro ao realizar a operacao!'
MSG_SUSP = 'Suspensa com sucesso!'


DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='webmaster@localhost')

