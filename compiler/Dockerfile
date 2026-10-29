# Sandboxed LaTeX compiler (HLD §8). Build from the repo root:
#   docker compose build compiler

# ---------- stage 1: fetch a pinned, checksum-verified Tectonic binary ----------
FROM debian:bookworm-slim AS fetch
ARG TECTONIC_VERSION=0.15.0
ARG TARGETARCH
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
RUN set -eux; \
    case "${TARGETARCH:-amd64}" in \
      amd64) triple=x86_64-unknown-linux-musl;  sha=dfb82876f2986862996e564fa507a9e576e0c1e3bee63c2c1bd677c2543e6407 ;; \
      arm64) triple=aarch64-unknown-linux-musl; sha=1f59f9fb8eb65e8ba18658fc9016767e7d3e12488ded8b8fffa34254e51ce42c ;; \
      *) echo "unsupported arch ${TARGETARCH}"; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/tectonic.tgz \
      "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%40${TECTONIC_VERSION}/tectonic-${TECTONIC_VERSION}-${triple}.tar.gz"; \
    echo "${sha}  /tmp/tectonic.tgz" | sha256sum -c -; \
    tar -xzf /tmp/tectonic.tgz -C /usr/local/bin tectonic; \
    /usr/local/bin/tectonic --version

# ---------- stage 2: runtime ----------
FROM python:3.13-slim-bookworm
COPY --from=fetch /usr/local/bin/tectonic /usr/local/bin/tectonic

RUN useradd --system --uid 10001 --user-group --create-home --home-dir /home/compiler compiler
ENV XDG_CACHE_HOME=/opt/tectonic-cache \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN mkdir -p /opt/tectonic-cache && chown compiler:compiler /opt/tectonic-cache

# Pre-warm: compile every template once so the bundle files and format are cached in
# the image. This is the only time Tectonic has network access (HLD §8, §13.1).
COPY warmup/ /opt/warmup/
USER compiler
RUN set -eux; \
    mkdir -p /tmp/warmup; \
    for f in /opt/warmup/*.tex; do \
      tectonic --untrusted --chatter minimal --outdir /tmp/warmup "$f"; \
    done; \
    rm -rf /tmp/warmup; \
    # Prove the cache is complete for every template: compile again with no network.
    mkdir -p /tmp/check; \
    for f in /opt/warmup/*.tex; do \
      tectonic --untrusted --only-cached --chatter minimal --outdir /tmp/check "$f"; \
    done; \
    rm -rf /tmp/check

# The cache is read-only at runtime, even for the compiler user.
USER root
RUN chown -R root:root /opt/tectonic-cache && chmod -R a-w,a+rX /opt/tectonic-cache

COPY server.py /app/server.py
USER compiler
WORKDIR /tmp
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"]
CMD ["python", "/app/server.py"]
