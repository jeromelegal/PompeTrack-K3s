# Multi-stage runtime image: only the installed Python package and runtime
# dependencies are copied into the final image.
FROM python:3.12-slim AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /build
COPY requirements.txt pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir "setuptools>=68" \
    && pip install --prefix=/install --no-cache-dir -r requirements.txt \
    && pip install --prefix=/install --no-build-isolation --no-deps .

FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TMPDIR=/tmp \
    HOME=/tmp
WORKDIR /app
COPY --from=build /install /usr/local
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "wmedf.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--limit-concurrency", "2", "--timeout-keep-alive", "5"]
