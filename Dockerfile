# Image for run_server.py (the WhatsApp webhook) only. The voice loop and desktop
# tools need a real screen, microphone and speakers, so they run on the host.
FROM python:3.13-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 jarvis

COPY requirements-server.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt -c constraints.txt

COPY . .
RUN mkdir -p data && chown jarvis:jarvis data

USER jarvis
EXPOSE 8000
CMD ["python", "run_server.py"]
