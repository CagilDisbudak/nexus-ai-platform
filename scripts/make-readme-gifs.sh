#!/usr/bin/env bash
# Converts the videos recorded by apps/dashboard/e2e/readme-gifs.spec.ts into README GIFs (requires ffmpeg).
#   NEXUS_CAPTURE_GIFS=1 pnpm --dir apps/dashboard test:e2e readme-gifs && scripts/make-readme-gifs.sh
set -euo pipefail
cd "$(dirname "$0")/.."
RAW=docs/assets/gifs/raw
OUT=docs/assets/gifs
WIDTH=${NEXUS_GIF_WIDTH:-960}
FPS=${NEXUS_GIF_FPS:-12}
for video in "$RAW"/*.webm; do
  name=$(basename "$video" .webm)
  # Skip the blank first frames before the sign-in page renders.
  ffmpeg -loglevel error -y -ss 0.4 -i "$video" \
    -vf "fps=${FPS},scale=${WIDTH}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" \
    -loop 0 "$OUT/$name.gif"
  echo "$OUT/$name.gif $(du -h "$OUT/$name.gif" | cut -f1)"
done
