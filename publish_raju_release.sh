#!/usr/bin/env bash
set -euo pipefail

project_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=harsh-kr-jha/raju-hack
app_version=$(awk '$1 == "version:" { print $2; exit }' "$project_dir/raju_app/pubspec.yaml")
version=${app_version%+*}
version_code=${app_version##*+}
if [[ ! $app_version =~ ^[0-9]+\.[0-9]+\.[0-9]+\+[0-9]+$ ]]; then
  printf 'Expected an Android version and build number in pubspec.yaml.\n' >&2
  exit 1
fi
tag="v${version}-pilot"
asset="Raju-${version}.apk"
api_url=https://3.109.134.9
flutter=${FLUTTER_BIN:-"$HOME/Downloads/flutter/bin/flutter"}
apksigner=${APKSIGNER_BIN:-"$HOME/Library/Android/sdk/build-tools/36.0.0/apksigner"}
aapt=${AAPT_BIN:-"$(dirname "$apksigner")/aapt"}
export JAVA_HOME=${JAVA_HOME:-"/Applications/Android Studio.app/Contents/jbr/Contents/Home"}
apk=${1:-}
if [[ -n $apk && $apk != /* ]]; then
  apk="$PWD/$apk"
fi

if ! gh auth status --hostname github.com; then
  gh auth login --hostname github.com --web
fi
if gh release view "$tag" --repo "$repo" >/dev/null 2>&1; then
  printf 'Release %s already exists. Check its assets before publishing again.\n' "$tag" >&2
  exit 1
fi
status=$(curl --silent --show-error --max-time 15 --output /dev/null --write-out '%{http_code}' "$api_url/me")
if [[ $status != 401 ]]; then
  printf 'Raju API returned HTTP %s. Expected HTTP 401 without sign-in.\n' "$status" >&2
  exit 1
fi

cd "$project_dir/raju_app"
if [[ -z $apk ]]; then
  test -f android/app/google-services.json
  test -f android/key.properties
  "$flutter" build apk --release "--dart-define=RAJU_API=$api_url"
  apk=build/app/outputs/flutter-apk/app-release.apk
fi
"$apksigner" verify "$apk"
manifest=$("$aapt" dump badging "$apk")
if [[ $manifest != "package: name='in.raju.raju' versionCode='$version_code' versionName='$version'"* ]]; then
  printf 'Expected the signed Raju %s APK with version code %s.\n' "$version" "$version_code" >&2
  exit 1
fi
release_dir=$(mktemp -d "build/raju-release.XXXXXXXX")
trap 'rm -f "$release_dir/$asset"; rmdir "$release_dir"' EXIT
ln "$apk" "$release_dir/$asset"
release_target=${RAJU_RELEASE_TARGET:-$(gh api "repos/$repo/commits/main" --jq '.sha')}
gh release create "$tag" "$release_dir/$asset" --repo "$repo" \
  --target "$release_target" --prerelease --title "Raju ${version} Android pilot" \
  --notes 'Meet Raju, your AI companion in your own language. This pilot gives Raju a consistent look across chat and family views, credits Sarvam AI, and adds chat starters for meals, walks, digestion, and doctor notes. Parents choose what to remember and share.'
gh release view "$tag" --repo "$repo" --json url,assets --jq '.url, (.assets[] | .url)'
