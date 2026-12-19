FROM registry.phylcero.fr/garth/pompetrack/python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && mkdir -p /tmp/wmedf-fhir \
    && chown -R 10001:10001 /tmp/wmedf-fhir

COPY . .
COPY ./entrypoint.sh /app/entrypoint.sh
RUN chmod 0555 /app/entrypoint.sh

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    WMEDF_TEMP_DIR=/tmp/wmedf-fhir
USER 10001:10001
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
