# GraphVoice_AI 後端容器：FastAPI、Tesseract（eng）與 OpenCV。
# 容器內沒有 macOS 系統朗讀與 whisper-cli；朗讀改由瀏覽器本機語音，錄音轉寫回報 unavailable，文字查詢不受影響。
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MPLCONFIGDIR=/tmp/matplotlib

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/backend
COPY requirements.lock ./
RUN pip install -r requirements.lock

COPY app ./app
COPY prompts ./prompts
COPY scripts ./scripts
COPY tests ./tests
COPY research/evidence ./research/evidence
COPY pyproject.toml ./

RUN useradd --create-home --uid 10001 graphvoice && chown -R graphvoice /srv/backend
USER graphvoice

EXPOSE 8100
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/healthz', timeout=2)"
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100", "--no-access-log"]
