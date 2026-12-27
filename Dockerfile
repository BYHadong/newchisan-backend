FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN DEBUG=False SECRET_KEY=build-only-secret python manage.py collectstatic --noinput

EXPOSE 8080

CMD ["sh", "-c", "if [ \"${RUN_MIGRATIONS_ON_STARTUP:-false}\" = \"true\" ]; then python manage.py migrate --noinput; fi && exec gunicorn config.wsgi:application --preload --bind 0.0.0.0:${PORT:-8080} --workers 2 --threads 4 --timeout 60"]
