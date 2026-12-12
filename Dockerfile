FROM python:3.12-slim
# fpcalc (Chromaprint) powers the audio match check; fonts are used for sample cover art
RUN apt-get update && apt-get install -y --no-install-recommends libchromaprint-tools fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home --uid 10001 portal && mkdir -p /data && chown portal /data
USER portal
ENV DSP_DATA_DIR=/data PYTHONUNBUFFERED=1
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8090/api/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090", "--workers", "1", "--no-server-header"]
