FROM python:3.11-slim

WORKDIR /app

# python:3.11-slim ships with no fonts at all. Without this, Pillow's
# ImageFont.truetype() raises, generate_post_image falls back to
# load_default(), and every Hebrew character in a generated post image comes
# out as an empty box — silently, with a published post to show for it.
# DejaVu covers Hebrew; fonts-dejavu-core is the smallest package with it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
