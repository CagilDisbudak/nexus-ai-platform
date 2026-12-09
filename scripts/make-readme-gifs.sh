#!/usr/bin/env bash
# Converts the videos recorded by apps/dashboard/e2e/readme-gifs.spec.ts into README GIFs (requires ffmpeg).
#   NEXUS_CAPTURE_GIFS=1 pnpm --dir apps/dashboard test:e2e readme-gifs && scripts/make-readme-gifs.sh
# `<name>.start` holds the second at which a story begins (after sign-in); `<name>.cuts` lists "from to" seconds of
# waits for a model to remove, so the GIF does not show long loading states.
set -euo pipefail
cd "$(dirname "$0")/.."
RAW=docs/assets/gifs/raw
OUT=docs/assets/gifs
WIDTH=${NEXUS_GIF_WIDTH:-960}
FPS=${NEXUS_GIF_FPS:-10}
for marker in "$RAW"/*.start; do
  name=$(basename "$marker" .start)
  [ -f "$RAW/$name.webm" ] || continue
  keep="gte(t,$(cat "$marker"))"
  if [ -f "$RAW/$name.cuts" ]; then
    while read -r from to; do
      [ -n "$from" ] && keep="$keep*not(between(t,$from,$to))"
    done < "$RAW/$name.cuts"
  fi
  ffmpeg -loglevel error -y -i "$RAW/$name.webm" \
    -vf "fps=25,select='$keep',setpts=N/25/TB,fps=${FPS},scale=${WIDTH}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=192:stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a:diff_mode=rectangle" \
    -loop 0 "$OUT/$name.gif"
  echo "$OUT/$name.gif $(du -h "$OUT/$name.gif" | cut -f1) $(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/$name.gif")s"
done
