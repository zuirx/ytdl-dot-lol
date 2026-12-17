from pathlib import Path
from dotenv import load_dotenv
import os
import shutil
import sys
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
load_dotenv(os.path.join(BASE_DIR,".env"))
SECRET_KEY = os.getenv("SECRET_KEY")

DEBUG = False

ALLOWED_HOSTS = ['ytdl.lol','www.ytdl.lol','m.ytdl.lol','127.0.0.1'] # <-- change this

WHITENOISE_MAX_AGE = 31536000

STATIC_URL = 'static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
STATICFILES_DIRS = [
    BASE_DIR / "static",
]

STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

CORS_ALLOW_ALL_ORIGINS = True  

INSTALLED_APPS = [
    'corsheaders',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'main',
    'thumb',
]


MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'main.middleware.AnalyticsMiddleware',
]

ROOT_URLCONF = 'ytdl.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'main' / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'ytdl.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'file': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'ytdl.log',
            'maxBytes': 5_000_000,
            'backupCount': 3,
            'formatter': 'default',
        },
    },
    'formatters': {
        'default': {
            'format': '{asctime} {levelname} {name} {message}',
            'style': '{',
        },
    },
    'loggers': {
        'main': {
            'handlers': ['file'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True
STATIC_URL = 'static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Celery Configuration
CELERY_BROKER_URL = 'redis://localhost:6379/0'
CELERY_RESULT_BACKEND = 'redis://localhost:6379/0'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = TIME_ZONE
CELERY_WORKER_MAX_TASKS_PER_CHILD = 50

CELERY_BEAT_SCHEDULE = {
    'update-ytdlp-every-hour': {
        'task': 'main.tasks.update_ytdlp_task',
        'schedule': 3600.0,
    },
    'cleanup-old-files-every-5-mins': {
        'task': 'main.tasks.cleanup_old_files_task',
        'schedule': 300.0,
    },
    'daily-best-video-test': {
        'task': 'main.tasks.daily_best_video_test_task',
        'schedule': crontab(hour=12, minute=0),  # 09:00 America/Sao_Paulo (UTC-3)
    },
}

# Application Constants
MAX_VIDEO_DURATION = 7200  # 2 hours
DIR_DOWNLOAD = 'content-downloads'
DIR_MIX = 'content-mix'
DIR_PLAYLIST = 'content-playlist'

# Daily YouTube link processing limit per IP
YOUTUBE_DAILY_LIMIT = 15

# Node.js path for yt-dlp JS runtime (used by n-sig challenges on YouTube)
NODEJS_WIN = r'C:\Program Files\nodejs\node.exe'
NODEJS_LIN = '/usr/local/bin/node'
NODEJS = NODEJS_WIN if sys.platform == 'win32' else NODEJS_LIN
# Allow override via env var
if os.getenv('NODEJS_PATH'):
    NODEJS = os.getenv('NODEJS_PATH')
# Fallback to whatever is in PATH
if not os.path.exists(NODEJS):
    NODEJS = shutil.which('node') or NODEJS
