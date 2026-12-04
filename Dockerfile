# Base images are pinned by digest (@sha256): the tag is only a label.
# To update one: docker buildx imagetools inspect <tag> and paste the new digest.
# Multi-stage build for smaller final image
FROM python:3.11-slim@sha256:65bd3d9f1d7fa268dd1909973ba7eb4bdf41f6dcf2cfbe76ba9528b170f3fd79 AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy and install Python dependencies
COPY requirements.txt requirements-billing.txt requirements-cpu.lock requirements-gpu.lock ./
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir pip==26.3
# torch from PyPI bundles ~16 CUDA/triton wheels (several GB) even when nothing
# will ever use a GPU. CPU builds take the same versions from PyTorch's CPU
# index first (keep the two pins in step with requirements.txt).
ARG GPU=0
RUN if [ "$GPU" != "1" ]; then \
      pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu \
        torch==2.11.0 torchvision==0.26.0; \
    fi
# Every other Python package comes from a full lock (direct and transitive
# deps at exact versions) installed with --no-deps, so nothing unpinned gets
# in. requirements-gpu.lock adds the user-space CUDA libs (cuBLAS 12 + cuDNN 9
# for CTranslate2, onnx-asr + onnxruntime-gpu for Parakeet; the NVIDIA runtime
# injects the driver). pip check fails the build if a lock misses a dependency;
# the --no-index pass fails it if requirements*.txt lists something the lock
# does not have. The billing deps are installed always so one image serves
# both modes; they are only imported when BILLING_ENABLED is set.
#
# onnxruntime and onnxruntime-gpu are two distributions of ONE import package:
# both write onnxruntime/capi/, and whichever pip unpacks last is the one that
# runs. The GPU lock needs both names (faster-whisper requires "onnxruntime",
# so pip check fails without it), and inside one pip install the CPU wheel
# landed last: Parakeet got only the CPU provider and every transcription ran
# on the CPU. So the GPU build writes onnxruntime-gpu again on top (same
# version, from the lock) and fails unless the CUDA provider is compiled in.
# get_available_providers() lists what the build has, no GPU needed at build time.
RUN if [ "$GPU" = "1" ]; then LOCK=requirements-gpu.lock; else LOCK=requirements-cpu.lock; fi \
 && pip install --no-cache-dir --no-deps -r "$LOCK" \
 && if [ "$GPU" = "1" ]; then \
      pip install --no-cache-dir --no-deps --force-reinstall \
        "$(grep -E '^onnxruntime-gpu==' requirements-gpu.lock)" \
      && python -c "import onnxruntime as o, sys; p = o.get_available_providers(); print('onnxruntime providers:', p); sys.exit('CUDAExecutionProvider' not in p)"; \
    fi \
 && pip check \
 && pip install --no-index --no-deps -q -r requirements.txt -r requirements-billing.txt

# Keep Kokoro separate so voice-only updates reuse the main dependency layers.
COPY requirements-kokoro.lock ./
RUN pip install --no-cache-dir --no-deps -r requirements-kokoro.lock && pip check

# Hindi speech is opt-in: its separate environment avoids changing the main
# application's pinned dependencies. Disabled by default to save disk space.
ARG ENABLE_MITHI=0
COPY requirements-mithi.lock ./
RUN mkdir -p /opt/mithi /opt/openshorts/mithi \
 && if [ "$ENABLE_MITHI" = "1" ]; then \
      python -m venv /opt/mithi \
      && /opt/mithi/bin/pip install --no-cache-dir uv==0.12.19 \
      && /opt/mithi/bin/uv pip install --no-cache --no-deps --python /opt/mithi/bin/python \
           --index https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match -r requirements-mithi.lock \
      && /opt/mithi/bin/uv pip check --python /opt/mithi/bin/python \
      && /opt/mithi/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Oomni/mithi-v2-flash', revision='1fc0dd68496a2483508ec764d310146c41ff90be', local_dir='/opt/openshorts/mithi', allow_patterns=['run.py','config.json','*.safetensors','indic_encoder/*','LICENSE'])"; \
    fi

# PyTorch's C++ headers and static build metadata are unnecessary for inference.
# Remove them in the builder before copying the environment into the final image.
RUN if [ "$GPU" != "1" ]; then \
      python -c "import pathlib, shutil, torch; p = pathlib.Path(torch.__file__).parent; [shutil.rmtree(p / name, ignore_errors=True) for name in ('include', 'share', 'test')]"; \
    fi

# osrender (osrender/, Rust): renders a reframed clip in one pass on the GPU
# (gpu_render.py). Only GPU builds compile it; the CPU image ships without it
# and renders through ffmpeg. It links the same Debian FFmpeg libraries the
# final stage installs, so both stages must stay on the same Debian release.
FROM rust:1-slim-trixie@sha256:7eab7ce19273ce785e0ca7578bdf7bc1fcbae621775a8197379a04c9f6e03cd5 AS osrender
ARG GPU=0
COPY osrender /src/osrender
RUN mkdir -p /out && if [ "$GPU" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends \
        pkg-config clang libclang-dev libavcodec-dev libavformat-dev libavutil-dev \
        libavfilter-dev libavdevice-dev libswscale-dev libswresample-dev libass-dev \
      && rm -rf /var/lib/apt/lists/* \
      && cd /src/osrender && cargo build --release --locked \
      && cp target/release/osrender /out/; \
    fi

# Final stage
FROM python:3.11-slim@sha256:65bd3d9f1d7fa268dd1909973ba7eb4bdf41f6dcf2cfbe76ba9528b170f3fd79

WORKDIR /app

# Install FFmpeg, OpenCV deps, Node.js + npm + git (for yt-dlp JS + bgutil build).
# fontconfig + fonts-liberation back the subtitle font choices: without real
# fonts libass falls back to DejaVu for every UI option (issue #57).
# fonts-noto-core (~42 MB) is the glyph fallback for every other script:
# Arabic, Hebrew, Devanagari, Bengali, Thai... burned as tofu boxes without it
# (issue #89). libass shapes and orders RTL text itself once a font has the glyphs.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg espeak-ng \
    curl \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    git \
    fontconfig \
    fonts-liberation \
    fonts-noto-core \
    fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

# Rhubarb supplies timed mouth shapes for English dialogue on x86-64. Other
# architectures keep the lightweight audio-activity fallback in factory_render.
ARG TARGETARCH
RUN if [ "$TARGETARCH" = "amd64" ]; then \
      curl -fsSL --retry 3 -o /tmp/rhubarb.zip https://github.com/DanielSWolf/rhubarb-lip-sync/releases/download/v1.14.0/Rhubarb-Lip-Sync-1.14.0-Linux.zip \
      && echo 'a9a9074862cff47b2d59b8bf399a678a3b0b74f9452ad6ad94cb292913dd8667  /tmp/rhubarb.zip' | sha256sum -c - \
      && python -c "import zipfile; z=zipfile.ZipFile('/tmp/rhubarb.zip'); p='Rhubarb-Lip-Sync-1.14.0-Linux/'; z.extractall('/opt', [n for n in z.namelist() if n.startswith(p+'res/') or n in (p+'rhubarb', p+'LICENSE.md')])" \
      && chmod 755 /opt/Rhubarb-Lip-Sync-1.14.0-Linux/rhubarb \
      && ln -s /opt/Rhubarb-Lip-Sync-1.14.0-Linux/rhubarb /usr/local/bin/rhubarb \
      && rm /tmp/rhubarb.zip; \
    fi

# Node.js 22 from NodeSource: Debian's nodejs package is Node 20, which no
# longer gets security fixes. The bgutil token provider below runs on it.
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Deno JS runtime — required by yt-dlp for some extractor challenges.
COPY --from=denoland/deno:bin@sha256:b507583d3c68ba69f3ed2ce5969ae5b8b70f43421c781279c7aea06435263543 /deno /usr/local/bin/deno

# Helper token provider, baked in as a local Node script (no separate service).
RUN git clone --depth 1 https://github.com/Brainicism/bgutil-ytdlp-pot-provider /opt/bgutil-provider \
    && cd /opt/bgutil-provider/server \
    && npm install --no-audit --no-fund \
    && npx tsc \
    && npm cache clean --force
ENV BGUTIL_SCRIPT_PATH=/opt/bgutil-provider/server/build/generate_once.js

# Copy virtual env from builder
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/mithi /opt/mithi
COPY --from=builder /opt/openshorts/mithi /opt/openshorts/mithi
# Empty on CPU builds.
COPY --from=osrender /out/ /usr/local/bin/
ENV PATH="/opt/venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1

# GPU runtime wiring — harmless no-ops on CPU builds / hosts without the
# NVIDIA runtime. LD_LIBRARY_PATH points at the pip-installed CUDA libs
# (paths simply don't exist in CPU images); DRIVER_CAPABILITIES asks the
# runtime for compute (CUDA) + video (NVENC) driver libs.
ENV LD_LIBRARY_PATH=/opt/venv/lib/python3.11/site-packages/nvidia/cublas/lib:/opt/venv/lib/python3.11/site-packages/nvidia/cudnn/lib:/opt/venv/lib/python3.11/site-packages/nvidia/cuda_runtime/lib:/opt/venv/lib/python3.11/site-packages/nvidia/cu13/lib
ENV NVIDIA_DRIVER_CAPABILITIES=compute,video,utility

# Latest yt-dlp (nightly — it updates frequently) plus its helper plugin.
# A cached layer keeps the build it was made with, so the floor is raised
# whenever YouTube ships a player the installed build cannot read (the JS
# challenges fail and every format goes missing).
RUN pip install --upgrade --pre --no-cache-dir "yt-dlp[default]>=2026.11.23" bgutil-ytdlp-pot-provider

# Copy application code
# Pinned, quantized Kokoro model for low-memory local skit voices.
RUN mkdir -p /opt/openshorts/kokoro \
 && curl -fsSL --retry 3 https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx -o /opt/openshorts/kokoro/kokoro-v1.0.int8.onnx \
 && curl -fsSL --retry 3 https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin -o /opt/openshorts/kokoro/voices-v1.0.bin \
 && echo '6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb  /opt/openshorts/kokoro/kokoro-v1.0.int8.onnx' | sha256sum -c - \
 && echo 'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d  /opt/openshorts/kokoro/voices-v1.0.bin' | sha256sum -c -

COPY . .

# Every ffmpeg the app starts goes through bin/ffmpeg, which caps its decoder
# and filter threads (docs/architecture/jobs-and-deploys.md). Uncapped, each
# one sized its pools to the whole machine; at 2 the same encode used less
# than half the CPU and finished sooner on a busy host, byte-identical.
ENV PATH="/app/bin:$PATH" FFMPEG_THREADS=2

# Register the bundled fonts (Anton for Impact) and the UI-name -> real-font
# aliases with fontconfig so libass resolves what the subtitle modal offers.
RUN mkdir -p /usr/local/share/fonts/openshorts \
    && cp fonts/*.ttf /usr/local/share/fonts/openshorts/ \
    && cp fonts/openshorts-fontmap.conf /etc/fonts/conf.d/60-openshorts.conf \
    && fc-cache -f

# Create a non-root user (Moved up)
RUN groupadd -r appuser && useradd -r -g appuser -d /app -s /sbin/nologin appuser

# Create directories including Ultralytics cache config. /app/.cache/huggingface
# exists in-image (appuser-owned via the chown below) so a persistent volume
# mounted there inherits writable ownership for the ASR model downloads.
RUN mkdir -p /app/library /app/uploads /app/output /app/.cache/huggingface /tmp/Ultralytics
# Fix permissions: /app for code/uploads, /tmp/Ultralytics for AI cache
RUN install -d -m 0700 -o appuser -g appuser /var/backups/openshorts && chown -R appuser:appuser /app /tmp/Ultralytics

# Switch to non-root user
USER appuser

# Pre-download YOLO model on build (now running as appuser)
RUN python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"

# Expose FastAPI port
EXPOSE 8000

# Run FastAPI app. --proxy-headers + --forwarded-allow-ips trust the reverse
# proxy's X-Forwarded-Proto so generated URLs (e.g. the OAuth redirect_uri) use
# https in production instead of the internal http scheme.
# --timeout-graceful-shutdown bounds how long uvicorn waits for in-flight
# connections once app.py's drain has handed it the SIGTERM. Without it the
# default is "forever": an open range download of /api/source kept the old
# container alive for the whole 900 s stop grace period on 2026-08-25, with
# its listening socket already closed, so Traefik sent half of all requests
# to a dead port (alternating 502/200) for 15 minutes.
# Readiness for the reverse proxy: Traefik (docker provider) only routes to
# containers whose health is "healthy", so a new instance gets no traffic until
# it answers and an instance that received SIGTERM (503 from /health/ready)
# is dropped within interval*retries, while its socket is still open. Coolify's
# rolling update also waits on this before stopping the old container. The
# app is up in ~3 s; start-period covers slow disks. curl is installed above
# for this: when the Coolify health check is enabled it replaces this
# HEALTHCHECK with its own curl/wget command, and an image without either
# reports unhealthy forever and every deploy rolls back (2026-08-25).
HEALTHCHECK --interval=5s --timeout=3s --start-period=30s --retries=2 \
  CMD curl -sf http://127.0.0.1:8000/health/ready > /dev/null || exit 1

# serve.py starts uvicorn with exactly those flags: one process by default,
# or (API_FRONT_WORKERS=N) an engine on a local socket plus N front processes
# on port 8000, so the API uses more than one core
# (docs/architecture/multiprocess-api.md). uvloop and httptools (in the
# locks) are picked up by uvicorn on their own.
CMD ["python", "serve.py"]
