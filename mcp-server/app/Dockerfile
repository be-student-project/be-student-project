FROM python:3.13.7-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN adduser --uid 10001 --disabled-password --gecos "" app
RUN pip install --no-cache-dir fastapi uvicorn[standard] aiohttp pydantic prometheus-client
WORKDIR /app
COPY . /app
USER 10001:10001
# Read-only rootfs friendly: write to /tmp only
ENV MPLCONFIGDIR=/tmp
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=2s --retries=3 CMD wget -qO- http://localhost:8080/health || exit 1
CMD ["uvicorn", "mcp_server:app", "--host", "0.0.0.0", "--port", "8080"]
