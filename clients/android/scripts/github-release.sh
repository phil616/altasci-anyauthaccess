#!/usr/bin/env bash
# Android-only GitHub release helpers. No service, frontend or container build is involved.
set -euo pipefail

android_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
repo_dir="$(cd "$android_dir/../.." && pwd)"
operation="${1:-}"
tag="${2:-}"

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
output() {
  printf '%s=%s\n' "$1" "$2"
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf '%s=%s\n' "$1" "$2" >> "$GITHUB_OUTPUT"
  fi
}

# Accept stable tags and the usual alpha/beta/rc prereleases; reject shell/ref ambiguity.
[[ "$tag" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(alpha|beta|rc)\.(0|[1-9][0-9]*))?$ ]] \
  || fail 'Use vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH-(alpha|beta|rc).N'
version="$(sed -nE 's/^[[:space:]]*versionName = "([^"]+)"[[:space:]]*$/\1/p' "$android_dir/app/build.gradle.kts")"
[[ "$version" == "${tag#v}" ]] || fail 'Tag must match Android versionName in app/build.gradle.kts'
asset="AnyAuth-${tag}-debug.apk"

case "$operation" in
  validate)
    output tag "$tag"
    output commit "$(git -C "$repo_dir" rev-parse HEAD)"
    ;;
  package)
    sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
    if [[ -z "$sdk" && -f "$android_dir/local.properties" ]]; then
      sdk="$(sed -n 's/^sdk\.dir=//p' "$android_dir/local.properties")"
    fi
    tools="$sdk/build-tools/37.0.0"
    [[ -x "$tools/apksigner" && -x "$tools/aapt2" ]] || fail 'Android build-tools 37.0.0 are required'
    apk="$android_dir/app/build/outputs/apk/debug/app-debug.apk"
    [[ -s "$apk" ]] || fail 'Build app-debug.apk first'
    "$tools/apksigner" verify "$apk"
    badging="$("$tools/aapt2" dump badging "$apk")"
    grep -Fxq 'application-debuggable' <<< "$badging" || fail 'Only debuggable APKs may be published'
    grep -Fq "name='com.altasci.aaa.authenticator.debug'" <<< "$badging" || fail 'Unexpected application ID'
    grep -Fq "versionName='${version}-debug'" <<< "$badging" || fail 'APK version does not match the tag'
    directory="$repo_dir/dist/github-release"
    mkdir -p "$directory"
    install -m 644 "$apk" "$directory/$asset"
    output asset "$asset"
    output path "$directory/$asset"
    output sha256 "$(sha256sum "$directory/$asset" | cut -d ' ' -f 1)"
    ;;
  publish)
    : "${GH_TOKEN:?GitHub token is required}" "${GH_REPO:?Repository is required}"
    : "${SOURCE_SHA:?Source commit is required}" "${EXPECTED_SHA256:?APK digest is required}"
    [[ "$SOURCE_SHA" =~ ^[0-9a-f]{40}$ && "$EXPECTED_SHA256" =~ ^[0-9a-f]{64}$ ]] || fail 'Invalid build metadata'
    [[ "$(git -C "$repo_dir" rev-parse HEAD)" == "$SOURCE_SHA" ]] || fail 'Checkout differs from the tested source'
    [[ "${RELEASE_ASSET:-}" == "$asset" ]] || fail 'Unexpected asset name'
    directory="$repo_dir/github-release"
    [[ -f "$directory/$asset" && ! -L "$directory/$asset" ]] || fail 'APK is missing'
    [[ "$(find "$directory" -mindepth 1 | wc -l)" -eq 1 ]] || fail 'Release must contain exactly one APK'
    actual="$(sha256sum "$directory/$asset" | cut -d ' ' -f 1)"
    [[ "$actual" == "$EXPECTED_SHA256" ]] || fail 'APK digest differs from the build output'
    temporary="$(mktemp -d)"
    trap 'rm -rf "$temporary"' EXIT

    # A 404 is absence; authentication, permission, rate-limit and network errors are failures.
    optional_api() {
      if gh api "$1" > "$temporary/response.json" 2> "$temporary/api-error"; then
        return 0
      fi
      if grep -Fq '(HTTP 404)' "$temporary/api-error"; then
        return 1
      fi
      cat "$temporary/api-error" >&2
      fail 'GitHub API lookup failed'
    }
    if optional_api "repos/$GH_REPO/releases/tags/$tag"; then
      fail 'Release or draft already exists; inspect it before recovery. Published assets are never overwritten'
    fi

    verify_tag() {
      local kind object
      kind="$(jq -r '.object.type' "$temporary/response.json")"
      object="$(jq -r '.object.sha' "$temporary/response.json")"
      for _ in {1..8}; do
        [[ "$kind" == tag ]] || break
        gh api "repos/$GH_REPO/git/tags/$object" > "$temporary/response.json"
        kind="$(jq -r '.object.type' "$temporary/response.json")"
        object="$(jq -r '.object.sha' "$temporary/response.json")"
      done
      [[ "$kind" == commit && "$object" == "$SOURCE_SHA" ]] || fail 'Tag does not point to the tested commit'
    }
    if optional_api "repos/$GH_REPO/git/ref/tags/$tag"; then
      verify_tag
    else
      [[ "${RELEASE_EVENT:-}" == workflow_dispatch ]] || fail 'The pushed tag no longer exists'
      tag_object="$(gh api --method POST "repos/$GH_REPO/git/tags" \
        -f tag="$tag" -f message="Release $tag" -f object="$SOURCE_SHA" -f type=commit --jq .sha)"
      gh api --method POST "repos/$GH_REPO/git/refs" \
        -f ref="refs/tags/$tag" -f sha="$tag_object" > /dev/null
    fi

    # Keep the checksum in the description so the APK is the only uploaded release asset.
    {
      printf '## AnyAuth Android 调试版\n\n'
      printf '仅提供可安装的 Debug APK，适用于 Android 11 及以上。\n\n'
      printf -- '- 文件：`%s`\n- 源提交：`%s`\n- SHA-256：`%s`\n\n' "$asset" "$SOURCE_SHA" "$actual"
      printf '安装包使用调试签名；默认临时 runner 的签名密钥可能变化，可配置固定调试密钥以便覆盖安装。\n'
    } > "$temporary/notes.md"
    printf '\n' >> "$temporary/notes.md"
    # Append generated change notes without adding any additional release files.
    gh api --method POST "repos/$GH_REPO/releases/generate-notes" \
      -f tag_name="$tag" -f target_commitish="$SOURCE_SHA" --jq .body >> "$temporary/notes.md"
    arguments=(--verify-tag --draft --title "AnyAuth $tag (Debug)" --notes-file "$temporary/notes.md")
    if [[ "$tag" == *-* ]]; then
      arguments+=(--prerelease)
    fi
    gh release create "$tag" "$directory/$asset" "${arguments[@]}"
    gh release view "$tag" --json isDraft,assets > "$temporary/release.json"
    jq -e --arg name "$asset" '.isDraft == true and (.assets | length) == 1 and .assets[0].name == $name' \
      "$temporary/release.json" > /dev/null || fail 'Draft asset list is unexpected'
    gh release download "$tag" --pattern "$asset" --dir "$temporary/verify"
    downloaded="$(sha256sum "$temporary/verify/$asset" | cut -d ' ' -f 1)"
    [[ "$downloaded" == "$actual" ]] || fail 'Uploaded APK digest differs from the build output'
    gh api "repos/$GH_REPO/git/ref/tags/$tag" > "$temporary/response.json"
    verify_tag
    gh release edit "$tag" --draft=false
    ;;
  *) fail 'Usage: github-release.sh {validate|package|publish} vMAJOR.MINOR.PATCH' ;;
esac
