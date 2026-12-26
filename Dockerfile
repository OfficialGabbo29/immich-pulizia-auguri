FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/OfficialGabbo29/immich-pulizia-auguri" \
      org.opencontainers.image.description="Pulizia automatica di immagini, GIF e video di auguri per Immich" \
      org.opencontainers.image.licenses="MIT"
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir requests pillow flask waitress \
       rapidocr==3.10.1 onnxruntime==1.32.0 rapidfuzz==4.0.1 \
    && python -c "from rapidocr import RapidOCR; RapidOCR()"
ARG APP_VERSION=dev
COPY app.py /app/app.py
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data APP_VERSION=$APP_VERSION \
    IMMICH_URL=http://immich:2283 INTERVAL_HOURS=6 MAX_VIDEO_SECONDS=120 FRAMES_PER_VIDEO=8
VOLUME /data
EXPOSE 8080
CMD ["python", "/app/app.py"]
