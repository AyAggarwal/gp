# One image for the app and the lab worker, built on the box by doco-cd from the commit it deploys. Pinned: the base
# image and uv by digest, Node by checksum, Python packages by uv.lock, npm packages by package-lock.json.
# The lab worker runs model-written commands and `make check` in bubblewrap sandboxes that see this image read-only,
# so the image carries every tool `make check` needs (git, make, Postgres 17 for the tests, Node).
FROM python:3.12-slim@sha256:b18b261e1b4974b4f321451ad5251ded85abb22c2b8b262da527dda1d031ab30
RUN apt-get update && apt-get install -y --no-install-recommends \
      postgresql-17 postgresql-client-17 git make bubblewrap curl ca-certificates xz-utils \
    && rm -rf /var/lib/apt/lists/*
ARG TARGETARCH
RUN set -e; \
    case "$TARGETARCH" in \
      amd64) arch=x64; sha256="4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb" ;; \
      arm64) arch=arm64; sha256="6e51a2ada00f0011cc266f65d98922b403d7ad88f809ca2aa615a5fe1ce6e86c" ;; \
      *) echo "Unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/node.tar.xz "https://nodejs.org/dist/v24.22.3/node-v24.22.3-linux-$arch.tar.xz" \
    && echo "$sha256  /tmp/node.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 \
       --exclude CHANGELOG.md --exclude LICENSE --exclude README.md \
    && rm /tmp/node.tar.xz && node --version
COPY --from=ghcr.io/astral-sh/uv:0.11.32@sha256:df4cae8f3a96d175e2e5f992e597550000edbe78fdc2594d5cd8de1a217f504c /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:${PATH}"
WORKDIR /srv/gp
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project
COPY gpai/ui/package.json gpai/ui/package-lock.json /opt/ui/
RUN cd /opt/ui && npm ci --ignore-scripts --no-audit --no-fund && npm cache clean --force
COPY . .
RUN cd gpai/ui && ln -s /opt/ui/node_modules node_modules && npm run build && rm node_modules
RUN uv sync --locked
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health', timeout=4)"
