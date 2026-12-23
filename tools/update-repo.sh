#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APPS_ROOT="$(cd "$REPO_ROOT/.." && pwd)"

source /home/ambr3/ambr3-dev/tools/env.sh

copy_apk() {
  local app_dir="$1"
  local apk_src="$APPS_ROOT/$app_dir/android/app/build/outputs/apk/release/app-release.apk"
  if [[ ! -f "$apk_src" ]]; then
    echo "Missing release APK: $apk_src" >&2
    exit 1
  fi

  local aapt2="/home/ambr3/ambr3-dev/tools/android-sdk/build-tools/36.0.0/aapt2"
  local badging
  badging="$("$aapt2" dump badging "$apk_src" 2>/dev/null | head -n 1)"
  local pkg ver_code
  pkg="$(printf '%s\n' "$badging" | sed -n "s/^package: name='\([^']*\)'.*/\1/p")"
  ver_code="$(printf '%s\n' "$badging" | sed -n "s/.*versionCode='\([^']*\)'.*/\1/p")"

  mkdir -p "$REPO_ROOT/repo"
  cp "$apk_src" "$REPO_ROOT/repo/${pkg}_${ver_code}.apk"
  echo "Copied $app_dir -> repo/${pkg}_${ver_code}.apk"
}

copy_apk "calendar"
copy_apk "notes"

python3 "$REPO_ROOT/tools/build-index.py"
