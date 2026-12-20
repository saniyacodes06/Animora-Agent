# Setup and deployment

Two separate things:

| | What | Where |
|---|---|---|
| Full pipeline | Library, New learning, Generate video (LLM, Kokoro, Manim) | your own computer, in Docker |
| Public site | Library only, ready-made videos, no server and no key | Vercel, videos in a Google Cloud Storage bucket |

## Full pipeline on a Mac

1. Install Docker Desktop (Apple Silicon or Intel build), start it, and give it 8 GB of memory or more in
   Settings > Resources.
2. Then:

```sh
git clone https://github.com/saniyacodes06/Animora-Agent.git && cd Animora-Agent
./start.command     # the first start downloads several GB; later starts are quick
```

The site opens by itself at http://localhost:5174. From then on, double-click `start.command` in Finder. It runs demo
mode until `backend/.env` exists. The image holds Manim, LaTeX, FFmpeg, the Inter font, Kokoro with its English and Hindi
voices, and Node. Demo mode uses a fake LLM: no key and no cost, but the voice and the animation are real.

For real videos: copy `.env.example` to `backend/.env`, put the OpenRouter key in it, set `llm.locked: false` in
`config/pipeline.yaml` (do not commit that), and start again.

- Other commands: `docker compose exec -w /app/backend app python -m jee_explainer.cli validate`
- New Python packages: `docker compose build`. New npm packages: `docker compose up --build -V`.
- If scenes fail for lack of memory, lower `render.workers` in `config/pipeline.yaml`.
- The repo has no mp4 files. The library plays them from the bucket.

## Publish videos

Run on the computer that has all the mp4 files in `outputs/`. `gcloud` must be signed in to an account that can write to
the bucket.

```sh
python scripts/export_web.py --publish https://storage.googleapis.com/animora-library-saniyacodes06
gcloud storage cp <file> <gs:// name>     # once per "upload:" line the first command printed
```

Commit `web/site/`. The bucket is public (anyone can play a video, nobody can list or change it), so keep it
separate from `animora-videos-...`, which holds the other app's private videos. Google bills the traffic: a video is
about 15 MB.

Creating the bucket, once:

```sh
gcloud storage buckets create gs://animora-library-saniyacodes06 --project=<project> --location=asia-south1 --uniform-bucket-level-access
gcloud storage buckets add-iam-policy-binding gs://animora-library-saniyacodes06 --member=allUsers --role=roles/storage.legacyObjectReader
```

## Public site on Vercel

Import the GitHub repo in Vercel and set **Root Directory** to `web`. `web/vercel.json` holds the rest. There are no
environment variables. Every push to `main` deploys again.

Check it here first: `cd web && npm run build:library && npx vite preview`.
