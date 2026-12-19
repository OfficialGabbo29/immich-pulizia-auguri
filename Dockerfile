FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ita ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir requests pytesseract pillow flask waitress
COPY app.py /app/app.py
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data
VOLUME /data
EXPOSE 8080
CMD ["python", "/app/app.py"]
