FROM python:3.13.9-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN adduser --uid 10001 --disabled-password --gecos "" app
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
RUN rm -r /requirements.txt
WORKDIR /app
COPY . /app
USER 10001:10001
# Read-only rootfs friendly: write to /tmp only
ENV MPLCONFIGDIR=/tmp
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=2s --retries=3 CMD wget -qO- http://localhost:8080/health || exit 1
CMD ["uvicorn", "mcp_server:app", "--host", "0.0.0.0", "--port", "8080"]

FROM mysql:9.4.0 AS db
# takes files from scripts folder and puts in autorun folder (for sql) inside docker container.
# order files by number in chronological order for accurate execution (?)
COPY ./scripts/ /docker-entrypoint-initdb.d/
