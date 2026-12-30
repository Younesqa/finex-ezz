# The API for a server. Build from the root of the project:
#   docker build -f backend/Dockerfile -t finex-api .
# It holds no secret and no database tool: migrations run elsewhere, as the owner.
FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 --no-create-home finex \
    && install -d -o finex -g root -m 700 /data
COPY backend/app ./app

USER finex
EXPOSE 8000
# No access log: the addresses hold what people search for, such as customers' names.
# FORWARDED_ALLOW_IPS says which proxy may name the address of the client.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
