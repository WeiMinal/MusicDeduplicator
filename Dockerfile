ARG RUNTIME_IMAGE=standard
FROM python:3.12-slim AS standard
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libchromaprint-tools \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md LICENSE /build/
COPY src /build/src
RUN pip install --no-cache-dir /build
USER 65532:65532

# Set RUNTIME_IMAGE to an existing compatible local image to retain its decoders.
FROM ${RUNTIME_IMAGE} AS dashboard
WORKDIR /opt/musicdedup
COPY src/musicdedup ./musicdedup
ENV PYTHONDONTWRITEBYTECODE=1 XDG_STATE_HOME=/data/state XDG_CACHE_HOME=/data/cache
ENTRYPOINT ["python3", "-m", "musicdedup"]
CMD ["--help"]
