# Everything the pipeline and the quiz site need: Manim, LaTeX, FFmpeg, Kokoro with its voices, Node.
# Works on Apple Silicon and Intel. The repo itself is mounted at /app by compose.yaml, so code edits need no rebuild.
FROM node:22-bookworm-slim AS node

FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential pkg-config libcairo2-dev libpango1.0-dev \
      ffmpeg dvisvgm texlive-latex-base texlive-latex-recommended texlive-latex-extra \
      texlive-fonts-recommended texlive-science preview-latex-style \
      fonts-inter fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /app
# the CPU build of torch: the default one on Intel Linux brings gigabytes of CUDA
RUN pip install --no-cache-dir torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu
COPY backend/pyproject.toml backend/constraints.txt backend/
COPY backend/src backend/src
RUN pip install --no-cache-dir -e "backend[dev,render]" -c backend/constraints.txt

# Kokoro's model (~330 MB), its English and Hindi voices and spaCy's English model, inside the image
ENV HF_HOME=/opt/huggingface
RUN python -c "from kokoro import KPipeline as K; \
[list(K(lang_code=l, repo_id='hexgrad/Kokoro-82M')(t, voice=v)) for l, v, t in (('a', 'af_heart', 'Hello.'), ('h', 'hm_omega', 'नमस्ते'))]"

COPY web/package.json web/package-lock.json web/
RUN cd web && npm ci

EXPOSE 5174
# The API stays inside the container; the site's dev server passes /api on to it.
CMD ["sh", "-c", "python -m jee_explainer.cli serve $SERVE_ARGS & cd web && exec npm run dev -- --host 0.0.0.0 --strictPort"]
