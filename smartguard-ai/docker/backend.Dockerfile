# Imagens dos serviços Python. O comando do contêiner define qual serviço roda.
#   runtime        todos os serviços, menos o de análise
#   vision         análise de imagens no processador
#   vision-intel   o mesmo, com os programas da placa de vídeo Intel (docker-compose.intel.yml)
#   vision-nvidia  análise em placa NVIDIA (docker-compose.nvidia.yml)
ARG ULTRALYTICS_IMAGE=ultralytics/ultralytics:8.4.271-cpu@sha256:863d7e4b036b820678086f030f5e4faf1793014b6c53a97e8fc9b3ac3279026d

FROM ubuntu:24.04 AS build
ENV DEBIAN_FRONTEND=noninteractive UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/uv \
 && /opt/uv/bin/pip install --no-cache-dir uv==0.11.32
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN /opt/uv/bin/uv sync --frozen --no-dev --no-install-project

# Ubuntu 24.04 traz o FFmpeg com suporte a NVENC, VAAPI e Quick Sync.
FROM ubuntu:24.04 AS runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ffmpeg ca-certificates tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 smartguard \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin smartguard \
 && install -d -o smartguard -g smartguard /data /certs /run/smartguard /frigate
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY alembic.ini ./
COPY backend ./backend
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER smartguard
CMD ["python", "-m", "backend.api.app"]

# Modelos de detecção. O peso oficial é convertido para ONNX aqui, e não fica no repositório: ele tem licença própria
# (AGPL-3.0, ver models/README.md).
FROM ${ULTRALYTICS_IMAGE} AS models
ARG SMARTGUARD_MODELS=yolo26n
RUN pip install --no-cache-dir --root-user-action=ignore onnx==1.24.0 onnxslim==0.1.101 onnxruntime==1.32.0
COPY models/export.py /opt/smartguard/export.py
RUN cd /ultralytics && python /opt/smartguard/export.py /models ${SMARTGUARD_MODELS}

FROM build AS build-vision
RUN /opt/uv/bin/uv sync --frozen --no-dev --no-install-project --extra vision

FROM runtime AS vision
COPY --from=build-vision /opt/venv /opt/venv
COPY --from=models /models /models
COPY models/ambiente-* /models/
CMD ["python", "-m", "backend.workers", "vision"]

FROM vision AS vision-intel
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends intel-opencl-icd intel-media-va-driver \
 && rm -rf /var/lib/apt/lists/*
USER smartguard

FROM build AS build-nvidia
RUN /opt/uv/bin/uv sync --frozen --no-dev --no-install-project --extra nvidia

FROM runtime AS vision-nvidia
COPY --from=build-nvidia /opt/venv /opt/venv
COPY --from=models /models /models
COPY models/ambiente-* /models/
CMD ["python", "-m", "backend.workers", "vision"]
