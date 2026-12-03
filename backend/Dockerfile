FROM python:3.12.16-slim-trixie

ARG INSTALL_MEDIA=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# hadolint ignore=DL3008
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr tesseract-ocr-tur tesseract-ocr-eng fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 10001 deeppanda \
    && useradd --system --uid 10001 --gid deeppanda --no-create-home --shell /usr/sbin/nologin deeppanda \
    && install -d -o deeppanda -g deeppanda /data /ms-playwright

WORKDIR /app
COPY requirements.txt requirements-media.txt ./
RUN python -m pip install --no-cache-dir --upgrade "pip>=26.2,<27" "setuptools>=83,<85" \
    && python -m pip install --no-cache-dir -r requirements.txt
RUN if [ "$INSTALL_MEDIA" = "true" ]; then \
        python -m pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements-media.txt; \
    fi
# The runtime needs no package installer after its dependencies are installed.
RUN python -m playwright install --with-deps chromium \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get purge -y --auto-remove xvfb xserver-common \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip \
    && chmod -R a+rX /ms-playwright
COPY app ./app

USER 10001:10001

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
