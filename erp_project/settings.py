"""
Django settings for Enterprise ERP & 14-Stage Procurement Management System.
Supports automatic database resolution:
  1. DATABASE_URL (PostgreSQL)
  2. Local MySQL
  3. Local PostgreSQL
  4. SQLite fallback
"""
import os
import socket
from pathlib import Path
import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
IS_VERCEL = bool(os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV"))
BLOB_READ_WRITE_TOKEN = os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()
DEBUG = os.environ.get("DJANGO_DEBUG", "False" if IS_VERCEL else "True").lower() in ("1", "true", "yes")
if not DEBUG and not BLOB_READ_WRITE_TOKEN:
    raise ImproperlyConfigured("Set BLOB_READ_WRITE_TOKEN to persistent private storage in production.")

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("Set DJANGO_SECRET_KEY when DEBUG is disabled.")
    SECRET_KEY = "local-development-only-not-for-production"

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0,.vercel.app,.onrender.com").split(",")
    if h.strip()
]


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def resolve_database_config() -> dict:
    """
    Automatic DB resolution order:
      1. DATABASE_URL (PostgreSQL)
      2. Local MySQL (if configured and reachable / driver installed)
      3. Local PostgreSQL (if configured and reachable)
      4. SQLite fallback
    """
    force_sqlite = os.environ.get("FORCE_SQLITE", "").lower() in ("1", "true", "yes")
    if (IS_VERCEL or not DEBUG) and force_sqlite:
        raise ImproperlyConfigured("FORCE_SQLITE is not supported on Vercel or in production; configure a persistent PostgreSQL DATABASE_URL.")
    if force_sqlite:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }

    # 1. DATABASE_URL PostgreSQL
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if (IS_VERCEL or not DEBUG) and not database_url:
        raise ImproperlyConfigured("Set DATABASE_URL to a persistent PostgreSQL database before deploying in production.")
    if database_url:
        config = dj_database_url.parse(
            database_url,
            conn_max_age=600,
            ssl_require=os.environ.get("DATABASE_SSL", "False").lower() in ("1", "true", "yes"),
        )
        if config["ENGINE"] != "django.db.backends.postgresql":
            raise ImproperlyConfigured("DATABASE_URL must use a PostgreSQL connection URL.")
        return config

    # 2. Local MySQL
    mysql_db = os.environ.get("MYSQL_DATABASE", "").strip()
    mysql_host = os.environ.get("MYSQL_HOST", "127.0.0.1").strip()
    mysql_port = int(os.environ.get("MYSQL_PORT", "3306"))
    if mysql_db and _port_open(mysql_host, mysql_port):
        mysql_user = os.environ.get("MYSQL_USER", "root")
        mysql_password = os.environ.get("MYSQL_PASSWORD", "")
        mysql_driver = None
        try:
            import pymysql  # type: ignore
            pymysql.install_as_MySQLdb()
            mysql_driver = pymysql
        except ImportError:
            try:
                import MySQLdb  # type: ignore
                mysql_driver = MySQLdb
            except ImportError as exc:
                raise ImproperlyConfigured(
                    "MYSQL_DATABASE is configured and reachable, but neither PyMySQL nor mysqlclient is installed."
                ) from exc

        try:
            conn = mysql_driver.connect(
                host=mysql_host,
                port=mysql_port,
                user=mysql_user,
                password=mysql_password,
                database=mysql_db,
                connect_timeout=1,
            )
            conn.close()
        except mysql_driver.Error as exc:
            raise ImproperlyConfigured(
                "Could not connect to the configured local MySQL database. Check MYSQL_DATABASE, MYSQL_USER, MYSQL_PASSWORD, MYSQL_HOST, and MYSQL_PORT."
            ) from exc
        return {
            "ENGINE": "django.db.backends.mysql",
            "NAME": mysql_db,
            "USER": mysql_user,
            "PASSWORD": mysql_password,
            "HOST": mysql_host,
            "PORT": str(mysql_port),
            "OPTIONS": {"charset": "utf8mb4"},
        }

    # 3. Local PostgreSQL
    pg_db = os.environ.get("POSTGRES_DB", os.environ.get("PGDATABASE", "")).strip()
    pg_host = os.environ.get("POSTGRES_HOST", os.environ.get("PGHOST", "127.0.0.1")).strip()
    pg_port = int(os.environ.get("POSTGRES_PORT", os.environ.get("PGPORT", "5432")))
    if pg_db and _port_open(pg_host, pg_port):
        pg_user = os.environ.get("POSTGRES_USER", os.environ.get("PGUSER", "postgres"))
        pg_password = os.environ.get("POSTGRES_PASSWORD", os.environ.get("PGPASSWORD", ""))
        try:
            import psycopg  # type: ignore
        except ImportError as exc:
            raise ImproperlyConfigured(
                "POSTGRES_DB is configured and reachable, but psycopg is not installed."
            ) from exc
        try:
            with psycopg.connect(
                host=pg_host,
                port=pg_port,
                dbname=pg_db,
                user=pg_user,
                password=pg_password,
                connect_timeout=1,
            ):
                pass
        except psycopg.Error as exc:
            raise ImproperlyConfigured(
                "Could not connect to the configured local PostgreSQL database. Check POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_HOST, and POSTGRES_PORT."
            ) from exc
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": pg_db,
            "USER": pg_user,
            "PASSWORD": pg_password,
            "HOST": pg_host,
            "PORT": str(pg_port),
        }

    return {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }


DATABASES = {"default": resolve_database_config()}

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "core",
    "procurement",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "erp_project.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "frontend"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "erp_project.wsgi.application"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "frontend"]
STORAGES = {
    "default": {
        "BACKEND": (
            "core.storage.VercelBlobStorage"
            if BLOB_READ_WRITE_TOKEN
            else "django.core.files.storage.FileSystemStorage"
        ),
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = Path("/tmp/media") if IS_VERCEL else (BASE_DIR / "media")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": None,
}

# CORS & CSRF Settings
CORS_ALLOW_CREDENTIALS = True
_cors_env = os.environ.get("CORS_ALLOWED_ORIGINS", "").strip()
if _cors_env:
    CORS_ALLOWED_ORIGINS = [u.strip() for u in _cors_env.split(",") if u.strip()]
elif DEBUG:
    CORS_ALLOWED_ORIGIN_REGEXES = [
        r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    ]
else:
    CORS_ALLOWED_ORIGINS = []

CSRF_TRUSTED_ORIGINS = (
    [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    if DEBUG
    else []
)
_csrf_env = os.environ.get("CSRF_TRUSTED_ORIGINS", "").strip()
if _csrf_env:
    CSRF_TRUSTED_ORIGINS.extend([u.strip() for u in _csrf_env.split(",") if u.strip()])

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "True" if not DEBUG else "False").lower() in ("1", "true", "yes")
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = os.environ.get("CSRF_COOKIE_SAMESITE", "Lax")
CSRF_COOKIE_SECURE = os.environ.get("CSRF_COOKIE_SECURE", "True" if not DEBUG else "False").lower() in ("1", "true", "yes")
