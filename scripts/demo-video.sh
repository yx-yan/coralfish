#!/usr/bin/env bash
# Records the README demo GIF from a real Mock-mode run (frontend/e2e/demo-video.spec.ts).
# Needs ffmpeg and a built frontend (`npm run build`). Usage: scripts/demo-video.sh
set -euo pipefail
cd "$(dirname "$0")/../frontend"

rm -rf test-results/demo-video
# A short projects path, so the folder shown in the header reads well.
projects=/tmp/Coralfish
[ -e "$projects" ] && { echo "$projects exists; move it away first" >&2; exit 1; }
trap 'rm -rf "$projects"' EXIT
E2E_PROJECTS_DIR=$projects DEMO_VIDEO=1 E2E_MOCK_DELAY_MS="${E2E_MOCK_DELAY_MS:-12}" \
  npx playwright test e2e/demo-video.spec.ts --project desktop --reporter list
video=$(ls test-results/demo-video/*.webm | head -1)

out=../docs/screenshots/demo.gif
# 2x speed, 8 fps, 960 px wide, 64 colours without dithering: about 4-5 MB.
ffmpeg -loglevel error -y -i "$video" \
  -vf "setpts=PTS/2,fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" \
  "$out"
echo "Wrote $out ($(du -h "$out" | cut -f1))"
