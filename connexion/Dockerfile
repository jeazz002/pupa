FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/connexion
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock && useradd --uid 10001 --create-home connexion
COPY app ./app
COPY static ./static
COPY migrations ./migrations
COPY scripts/migrate.py scripts/start_server.py ./scripts/
USER connexion
CMD ["python", "scripts/start_server.py"]
