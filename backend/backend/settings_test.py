"""
Test settings for Smart-Fyp-Admin backend.

Inherits all settings from settings.py and overrides DATABASES to SQLite
:memory:. Used by pytest via pytest.ini DJANGO_SETTINGS_MODULE override.
"""
from .settings import *  # noqa: F401, F403

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}

# Speed up tests
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher',
]

# Disable cache lock to prevent rate-limiter bleed between tests
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'test-cache',
    }
}

DEBUG = True
IS_TESTING = True
ADMIN_REGISTRATION_SECRET = 'utc-test-only-admin-secret-2026'
