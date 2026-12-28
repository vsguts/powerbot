FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# Pillow's built-in font has no Cyrillic, and the usage chart is in Ukrainian.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY powerbot ./powerbot
COPY tools ./tools
CMD ["python", "-m", "powerbot.main"]
