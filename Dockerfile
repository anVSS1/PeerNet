FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Font for the PDF reports (accents, Greek, Cyrillic)
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-dejavu-extra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --system --uid 10001 --create-home peernet \
    && mkdir -p /app/logs /app/data \
    && chown -R peernet:peernet /app/logs /app/data
USER peernet

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/live', timeout=3)"

# One worker on purpose: reviews run in background threads of this process.
CMD ["gunicorn", "--worker-class", "gthread", "--workers", "1", "--threads", "32", "--timeout", "120", "--bind", "0.0.0.0:8000", "wsgi:app"]
