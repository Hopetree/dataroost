FROM python:3.12-slim-bookworm

ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    XDG_CONFIG_HOME=/config \
    XDG_DATA_HOME=/data \
    HOME=/data

LABEL org.opencontainers.image.title="DataRoost" \
      org.opencontainers.image.description="Local JSON sync hub and admin console for browser extensions and single-HTML apps" \
      org.opencontainers.image.source="https://github.com/Hopetree/dataroost" \
      org.opencontainers.image.licenses="MIT"

RUN python3 -m pip install --no-cache-dir --index-url "${PIP_INDEX_URL}" \
        "starlette==1.10.0" "uvicorn==0.58.0" \
    && groupadd --gid 10001 dataroost \
    && useradd --uid 10001 --gid dataroost --home-dir /data --no-create-home --shell /usr/sbin/nologin dataroost \
    && mkdir -p /opt/dataroost /data /config \
    && chown dataroost:dataroost /data /config \
    && chmod 700 /data

WORKDIR /opt/dataroost
COPY --chown=0:0 server/dataroost /opt/dataroost/dataroost
COPY --chown=0:0 config.example.toml /opt/dataroost/config.example.toml
COPY --chown=0:0 README.md /opt/dataroost/README.md
COPY --chown=0:0 docs /opt/dataroost/docs
COPY --chown=0:0 LICENSE /opt/dataroost/LICENSE
RUN chmod -R a+rX /opt/dataroost

VOLUME ["/data"]
EXPOSE 8654 8655
USER dataroost
STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8654/api/v1/health', timeout=3).close()"]

ENTRYPOINT ["python3", "-B", "-m", "dataroost"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8654"]
