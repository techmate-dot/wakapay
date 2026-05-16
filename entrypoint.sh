#!/bin/bash
set -e

echo "Running migrations..."
python3 manage.py makemigrations
python3 manage.py migrate
python3 manage.py collectstatic --noinput
python3 manage.py createhorillauser \
    --first_name admin --last_name admin \
    --username admin --password admin \
    --email admin@example.com --phone 1234567890 || true

exec gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 2 --timeout 120 horilla.wsgi:application
