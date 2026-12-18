"""WSGI entry point for hosts such as PythonAnywhere (or gunicorn: `gunicorn wsgi:application`)."""
import os
os.environ.setdefault("PRODUCTION", "1")   # secure cookies (the site is served over HTTPS)
from app import app as application
