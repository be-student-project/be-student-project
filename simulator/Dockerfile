FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir opcua==0.98.13 cryptography==41.0.3
COPY simulator/ /app/
COPY shared/machine_config.json /app/
EXPOSE 4840
CMD ["python","main.py"]
