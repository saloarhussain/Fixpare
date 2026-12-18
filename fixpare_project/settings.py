"""
Django settings for fixpare_project project.
Configured for local development & Vercel / Cloud deployment.
"""

from pathlib import Path
import os
import shutil

BASE_DIR = Path(__file__).resolve().parent.parent

# Load local environment variables from .env.local or .env if present
def _load_env_file(filepath):
    if filepath and filepath.exists():
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#') and '=' in line:
                        k, v = line.split('=', 1)
                        k, v = k.strip(), v.strip().strip('"\'')
                        if k not in os.environ:
                            os.environ[k] = v
        except Exception:
            pass

for _env_candidate in [
    BASE_DIR / '.env.local',
    BASE_DIR / '.env',
]:
    _load_env_file(_env_candidate)

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'django-insecure-fixpare-phone-parts-b2b-secret-key-2026')

DEBUG = os.environ.get('DJANGO_DEBUG', 'True') == 'True'

ALLOWED_HOSTS = ['*', '.vercel.app', 'localhost', '127.0.0.1']

CSRF_TRUSTED_ORIGINS = [
    'https://*.vercel.app',
    'https://fixpare.com',
    'https://www.fixpare.com',
    'http://127.0.0.1:8000',
    'http://localhost:8000',
]

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    
    # Custom apps
    'accounts.apps.AccountsConfig',
    'catalog.apps.CatalogConfig',
    'orders.apps.OrdersConfig',
    'core.apps.CoreConfig',
]

AUTH_USER_MODEL = 'accounts.CustomUser'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware', # Serves static files on Vercel/Production
    'core.middleware.EdgeCacheAndSessionUIMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'fixpare_project.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'catalog.context_processors.catalog_context',
                'orders.context_processors.cart_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'fixpare_project.wsgi.application'

# Database Configuration (PostgreSQL when DATABASE_URL/POSTGRES_URL is set, SQLite otherwise)
try:
    import dj_database_url
    _db_url = (
        os.environ.get('DATABASE_URL')
        or os.environ.get('POSTGRES_URL')
        or os.environ.get('POSTGRES_PRISMA_URL')
        or os.environ.get('NEON_DATABASE_URL')
        or ''
    ).strip()
    if _db_url:
        DATABASES = {
            'default': dj_database_url.parse(
                _db_url,
                conn_max_age=600,
                conn_health_checks=True,
                disable_server_side_cursors=True,
                ssl_require=True,
            )
        }
    else:
        # If on Vercel serverless read-only filesystem, copy db to temp dir (/tmp/db.sqlite3 on Linux)
        if os.environ.get('VERCEL'):
            import tempfile
            db_path = os.path.join(tempfile.gettempdir(), 'db.sqlite3')
            source_db = BASE_DIR / 'db.sqlite3'
            if not os.path.exists(db_path) and source_db.exists():
                shutil.copy2(source_db, db_path)
            DATABASES = {
                'default': {
                    'ENGINE': 'django.db.backends.sqlite3',
                    'NAME': db_path,
                }
            }
        else:
            DATABASES = {
                'default': {
                    'ENGINE': 'django.db.backends.sqlite3',
                    'NAME': BASE_DIR / 'db.sqlite3',
                }
            }
except ImportError:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 6},
    },
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}
WHITENOISE_USE_FINDERS = True
WHITENOISE_MAX_AGE = 31536000
WHITENOISE_MANIFEST_STRICT = False

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Email Configuration (Real SMTP when EMAIL_HOST is configured; console fallback for local dev)
EMAIL_HOST = os.environ.get('EMAIL_HOST', '').strip()
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True') == 'True'
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False') == 'True'
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND',
    'django.core.mail.backends.smtp.EmailBackend' if EMAIL_HOST else 'django.core.mail.backends.console.EmailBackend',
)
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', 'Fixpare B2B Supply <orders@fixpare.com>')

# Session & Auth persistence configuration (Signed cookies ensure sessions survive serverless cold starts)
SESSION_ENGINE = 'django.contrib.sessions.backends.signed_cookies'
SESSION_COOKIE_AGE = 86400 * 30  # 30 days
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_SAVE_EVERY_REQUEST = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_COOKIE_SECURE = not DEBUG

CSRF_COOKIE_AGE = 86400 * 30
CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SECURE = not DEBUG

LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'accounts:profile'
LOGOUT_REDIRECT_URL = 'core:home'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Shiprocket Automated Shipping Configuration
SHIPROCKET_BASE_URL = os.environ.get('SHIPROCKET_BASE_URL', 'https://apiv2.shiprocket.in/v1/external')
SHIPROCKET_EMAIL = os.environ.get('SHIPROCKET_EMAIL', '')
SHIPROCKET_PASSWORD = os.environ.get('SHIPROCKET_PASSWORD', '')
SHIPROCKET_PICKUP_LOCATION = os.environ.get('SHIPROCKET_PICKUP_LOCATION', 'Primary')
SHIPROCKET_CHANNEL_ID = os.environ.get('SHIPROCKET_CHANNEL_ID', '')
SHIPROCKET_WEBHOOK_TOKEN = os.environ.get('SHIPROCKET_WEBHOOK_TOKEN', '')
SHIPROCKET_AUTO_CREATE = os.environ.get('SHIPROCKET_AUTO_CREATE', 'True') == 'True'
SHIPROCKET_AUTO_ASSIGN_AWB = os.environ.get('SHIPROCKET_AUTO_ASSIGN_AWB', 'True') == 'True'
SHIPROCKET_AUTO_REQUEST_PICKUP = os.environ.get('SHIPROCKET_AUTO_REQUEST_PICKUP', 'True') == 'True'
SHIPROCKET_INR_RATE = float(os.environ.get('SHIPROCKET_INR_RATE', '83.1527'))
SHIPROCKET_DEFAULT_LENGTH = float(os.environ.get('SHIPROCKET_DEFAULT_LENGTH', '15'))
SHIPROCKET_DEFAULT_BREADTH = float(os.environ.get('SHIPROCKET_DEFAULT_BREADTH', '12'))
SHIPROCKET_DEFAULT_HEIGHT = float(os.environ.get('SHIPROCKET_DEFAULT_HEIGHT', '8'))
SHIPROCKET_DEFAULT_WEIGHT = float(os.environ.get('SHIPROCKET_DEFAULT_WEIGHT', '0.35'))
