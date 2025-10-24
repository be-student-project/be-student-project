FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN adduser --uid 10001 --disabled-password --gecos "" app
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
RUN rm -r /requirements.txt
WORKDIR /app
COPY . /app
USER 10001:10001
ENV MPLCONFIGDIR=/tmp
EXPOSE 8090
HEALTHCHECK --interval=60s --timeout=2s --retries=3 CMD wget -qO- http://localhost:8090/health || exit 1
CMD ["uvicorn", "mcp_server:app", "--host", "0.0.0.0", "--port", "8090"]

FROM mysql:8.4 AS db
COPY ./scripts/ /docker-entrypoint-initdb.d/
