FROM python:3.11-slim

# Metadata
LABEL maintainer="OpenFlexure Cloud Team"
LABEL description="FastAPI Backend for OpenFlexure Cloud Microscopy Platform"

# Nastavení pracovního adresáře
WORKDIR /app

# Instalace system dependencies
RUN apt-get update && apt-get install -y \
    gcc \
    postgresql-client \
    netcat-traditional \
    && rm -rf /var/lib/apt/lists/*

# Kopírování requirements
COPY requirements.txt .

# Instalace Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Kopírování aplikace
COPY main.py .
COPY database.py .
COPY models.py .
COPY schemas.py .
COPY mqtt_worker.py .

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
  CMD python -c "import requests; requests.get('http://localhost:8000/health')"

# Expose port
EXPOSE 8000

# Spuštění aplikace
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
