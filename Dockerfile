FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Explicit copies keep .env and local secrets out of the image.
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY main.py ./
RUN mkdir -p data/daily data/daily-reports

CMD ["python", "main.py"]
