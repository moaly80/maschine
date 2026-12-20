import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv('MP_DEBUG') == '1'
SECRET_KEY = os.environ.get('MP_SECRET_KEY') or ('local-testing-only-do-not-deploy-' * 3 if DEBUG else '')
if not DEBUG and len(SECRET_KEY) < 50:
    raise RuntimeError('Set a unique MP_SECRET_KEY of at least 50 characters.')
ALLOWED_HOSTS = [v.strip() for v in os.getenv('MP_HOSTS','localhost,127.0.0.1').split(',') if v.strip()]
ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
INSTALLED_APPS = ['django.contrib.auth','django.contrib.contenttypes','django.contrib.sessions','django.contrib.messages','django.contrib.staticfiles','ops']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware','whitenoise.middleware.WhiteNoiseMiddleware','django.contrib.sessions.middleware.SessionMiddleware','django.middleware.common.CommonMiddleware','django.middleware.csrf.CsrfViewMiddleware','django.contrib.auth.middleware.AuthenticationMiddleware','django.contrib.messages.middleware.MessageMiddleware','django.middleware.clickjacking.XFrameOptionsMiddleware','ops.middleware.PrivateMiddleware']
TEMPLATES = [{'BACKEND':'django.template.backends.django.DjangoTemplates','APP_DIRS':True,'OPTIONS':{'context_processors':['django.template.context_processors.request','django.contrib.auth.context_processors.auth','django.contrib.messages.context_processors.messages','ops.middleware.brand']}}]
AUTH_USER_MODEL = 'ops.User'
LOGIN_URL = '/login/'
AUTH_PASSWORD_VALIDATORS = [{'NAME':'django.contrib.auth.password_validation.'+s} for s in ['UserAttributeSimilarityValidator','MinimumLengthValidator','CommonPasswordValidator','NumericPasswordValidator']]
AUTH_PASSWORD_VALIDATORS[1]['OPTIONS']={'min_length':12}
LANGUAGE_CODE = 'ar'
TIME_ZONE = 'Africa/Cairo'
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR/'public-static'
MEDIA_ROOT = Path(os.getenv('MP_PRIVATE_FILES', str(BASE_DIR/'private-receipts')))
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024*1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024*1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000
SESSION_COOKIE_AGE = 60*60*8
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = SECURE_SSL_REDIRECT = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 31536000
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
if os.getenv('MP_TRUST_PROXY') == '1':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO','https')
if os.getenv('MP_DB_NAME'):
    DATABASES = {'default':{'ENGINE':'django.db.backends.postgresql','NAME':os.environ['MP_DB_NAME'],'USER':os.environ['MP_DB_USER'],'PASSWORD':os.environ['MP_DB_PASSWORD'],'HOST':os.getenv('MP_DB_HOST','localhost'),'PORT':os.getenv('MP_DB_PORT','5432'),'CONN_MAX_AGE':0,'OPTIONS':{'sslmode':'require'}}}
elif DEBUG:
    DATABASES = {'default':{'ENGINE':'django.db.backends.sqlite3','NAME':os.getenv('MP_SQLITE',str(BASE_DIR/'dev.sqlite3'))}}
else:
    raise RuntimeError('A PostgreSQL database must be configured in production.')
