#!/usr/bin/env bash
# Project-local Android Studio launcher for limited memory / Wayland graphics issues.
set -euo pipefail

aaa_project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
aaa_studio_bin="${AAA_STUDIO_BIN:-/snap/bin/android-studio}"
aaa_cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/3a-android-studio"
if [[ ! -x "$aaa_studio_bin" ]]; then
    printf 'Android Studio launcher not found: %s\nSet AAA_STUDIO_BIN to its executable.\n' "$aaa_studio_bin" >&2
    exit 1
fi
if [[ -z "${DISPLAY:-}" ]]; then
    printf 'This launcher needs an X11/XWayland desktop DISPLAY. Run it from your desktop terminal.\n' >&2
    exit 1
fi
mkdir -p "$aaa_cache_dir"
chmod 700 "$aaa_cache_dir"
aaa_vmoptions="$aaa_cache_dir/studio-safe.vmoptions"
# Studio adds these overrides to its bundled defaults. Do not edit the installed IDE.
cat > "$aaa_vmoptions" <<'OPTIONS'
-Xms256m
-Xmx1536m
-XX:ReservedCodeCacheSize=256m
-XX:ActiveProcessorCount=4
-Dawt.toolkit.name=XToolkit
-Dskiko.renderApi=SOFTWARE
-Dsun.java2d.opengl=false
-Dsun.java2d.xrender=false
OPTIONS
chmod 600 "$aaa_vmoptions"
printf 'Opening %s\nCompatibility mode: X11, software rendering, IDE heap 1536 MB.\n' "$aaa_project_dir"
exec env STUDIO_VM_OPTIONS="$aaa_vmoptions" SKIKO_RENDER_API=SOFTWARE \
    "$aaa_studio_bin" "$aaa_project_dir" "$@"
