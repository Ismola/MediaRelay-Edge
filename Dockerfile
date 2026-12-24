FROM python:3.13-slim-trixie AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MEDIARELAY_HOST=0.0.0.0
RUN groupadd --gid 10001 mediarelay && useradd --uid 10001 --gid 10001 --no-create-home mediarelay
WORKDIR /app
COPY pyproject.toml ./
COPY mediarelay ./mediarelay
LABEL org.opencontainers.image.title="MediaRelay Edge" \
      org.opencontainers.image.description="Distributed media delivery"

FROM base AS edge
RUN apt-get update && apt-get install -y --no-install-recommends gphoto2 && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir '.[edge]' \
    && mkdir -p /state /sources /run/mediarelay-network && chown mediarelay:mediarelay /state
ENV MEDIARELAY_STATE=/state
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["mediarelay"]
CMD ["edge"]

FROM base AS test
COPY tests ./tests
RUN pip install --no-cache-dir '.[edge,dev]'
CMD ["pytest", "-q"]

FROM edge AS runtime
