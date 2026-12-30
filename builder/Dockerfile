FROM debian:trixie-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends pandoc python3 python3-pil python3-yaml \
 && rm -rf /var/lib/apt/lists/*

COPY build.py /app/build.py

ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python3", "/app/build.py"]
