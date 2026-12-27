#!/usr/bin/env bash
set -euo pipefail

project_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=harsh-kr-jha/raju-hack
version=0.3.1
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
if [[ $manifest != "package: name='in.raju.raju' versionCode='4' versionName='$version'"* ]]; then
  printf 'Expected the signed Raju %s APK with version code 4.\n' "$version" >&2
  exit 1
fi
release_dir=$(mktemp -d "build/raju-release.XXXXXXXX")
trap 'rm -f "$release_dir/$asset"; rmdir "$release_dir"' EXIT
ln "$apk" "$release_dir/$asset"
gh release create "$tag" "$release_dir/$asset" --repo "$repo" \
  --prerelease --title "Raju ${version} Android pilot" \
  --notes 'A refreshed welcome screen and family Home for the Raju pilot. The signed APK uses the deployed Raju API and was built from the local pilot source.'
gh release view "$tag" --repo "$repo" --json url,assets --jq '.url, (.assets[] | .url)'
