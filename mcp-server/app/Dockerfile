FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

RUN apt-get update && apt-get install -y --no-install-recommends \
      gcc \
      g++ \
      cmake \
      make \
      ninja-build \
      default-libmysqlclient-dev \
      pkg-config \
      g++ cmake make libopenblas-dev \
      gcc default-libmysqlclient-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*

RUN adduser --uid 10001 --disabled-password --gecos "" app

COPY mcp-server/app/requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt && rm -f /requirements.txt

WORKDIR /app
COPY mcp-server/app/ /app/
COPY shared/machine_config.json /app/

USER 10001:10001
ENV MPLCONFIGDIR=/tmp
EXPOSE 8090

HEALTHCHECK --interval=60s --timeout=2s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://localhost:8090/health',timeout=2).getcode()==200 else sys.exit(1)"

CMD ["uvicorn","mcp_server:app","--host","0.0.0.0","--port","8090","--log-level","debug"]

