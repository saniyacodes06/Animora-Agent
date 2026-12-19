#!/bin/bash
# Mac: double-click to start the whole pipeline in Docker and open the site. Ctrl+C or closing the window stops it.
# With backend/.env it uses the real LLM (if config/pipeline.yaml has locked: false); without it, demo mode, no cost.
cd "$(dirname "$0")" || exit 1

if ! command -v docker >/dev/null; then
  echo "Install Docker Desktop first, then run this again: https://www.docker.com/products/docker-desktop/"
  open "https://www.docker.com/products/docker-desktop/"
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Starting Docker Desktop. Accept its terms if it asks..."
  open -a Docker
  for _ in $(seq 60); do docker info >/dev/null 2>&1 && break; sleep 3; done
  docker info >/dev/null 2>&1 || { echo "Docker did not start. Open Docker Desktop, then run this again."; exit 1; }
fi

if [ -f backend/.env ]; then
  export SERVE_ARGS=""
else
  export SERVE_ARGS="--demo"
  echo "No backend/.env: demo mode (fake AI answers, no cost)."
fi

echo "The first start downloads several GB and can take 15 minutes or more. Later starts take seconds."
( until curl -sf http://localhost:5174/api/health >/dev/null; do sleep 2; done; open http://localhost:5174 ) &
trap 'kill %1 2>/dev/null' EXIT
docker compose up --build
