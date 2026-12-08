FROM python:3.13-slim
WORKDIR /app
COPY server/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home beankit
COPY server /app/server
USER beankit
ENV BEANKIT_CONFIG_FILE=/private/beankit.json
CMD ["uvicorn", "server.beankit.app:configured_app", "--factory", "--host", "0.0.0.0", "--port", "3000", "--no-access-log", "--ws", "websockets", "--ws-max-size", "24576", "--ws-max-queue", "4", "--ws-ping-interval", "25", "--ws-ping-timeout", "20"]
