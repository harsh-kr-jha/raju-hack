#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")"
flutter_sdk="${RAJU_FLUTTER_SDK:-$HOME/Downloads/flutter}"
android_sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"

if [[ ! -x "$flutter_sdk/bin/flutter" ]]; then
  echo "Flutter is missing at $flutter_sdk. Set RAJU_FLUTTER_SDK to the extracted folder." >&2
  exit 1
fi

adb="$android_sdk/platform-tools/adb"
if [[ ! -x "$adb" ]]; then
  echo "Finish Android Studio setup and install Android SDK Platform-Tools." >&2
  exit 1
fi
device="$("$adb" devices | awk '$1 ~ /^emulator-/ && $2 == "device" {print $1; exit}')"
if [[ -z "$device" ]]; then
  echo "In Android Studio Device Manager, create and start an Android Virtual Device, then rerun this script." >&2
  exit 1
fi

export ANDROID_HOME="$android_sdk"
export PATH="$flutter_sdk/bin:$PATH"
if [[ ! -d raju_app/android ]]; then
  python3 raju_app/setup_android.py
fi
gradle_zip="${RAJU_GRADLE_ZIP:-$HOME/Downloads/gradle-9.5.0-bin.zip}"
if [[ -f "$gradle_zip" ]]; then
  python3 - "$gradle_zip" <<'PY'
from hashlib import file_digest, md5
import os
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile

source = Path(sys.argv[1])
wrapper = Path("raju_app/android/gradle/wrapper/gradle-wrapper.properties")
props = dict(line.split("=", 1) for line in wrapper.read_text().splitlines() if "=" in line)
url = props["distributionUrl"].replace(r"\:", ":")
archive = url.rsplit("/", 1)[-1]
gradle_home = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))

# Gradle uses the download URL's base-36 MD5 as a cache directory name.
number = int.from_bytes(md5(url.encode(), usedforsecurity=False).digest(), "big")
key = ""
while number:
    number, digit = divmod(number, 36)
    key = "0123456789abcdefghijklmnopqrstuvwxyz"[digit] + key
cache = gradle_home / "wrapper" / "dists" / archive.removesuffix(".zip") / key
if not (cache / (archive + ".ok")).is_file():
    with source.open("rb") as handle:
        digest = file_digest(handle, "sha256").hexdigest()
    if digest != props.get("distributionSha256Sum"):
        raise SystemExit(f"{source} does not match Gradle's published checksum for {archive}.")
    cache.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=cache, delete=False) as staging:
        staged_path = Path(staging.name)
        try:
            with source.open("rb") as handle:
                shutil.copyfileobj(handle, staging)
            staging.close()
            staged_path.replace(cache / archive)
        finally:
            staged_path.unlink(missing_ok=True)
    print(f"Using the verified Gradle ZIP from {source}")
PY
fi
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -r requirements-raju.txt

RAJU_LOCAL=1 .venv/bin/python -m uvicorn raju_server:app --host 127.0.0.1 --port 8000 &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true' EXIT
for ((attempt=0; attempt<30; attempt++)); do
  kill -0 "$server_pid" || exit 1
  if curl -fsS --max-time 1 http://127.0.0.1:8000/openapi.json >/dev/null 2>&1; then
    cd raju_app
    flutter run -d "$device" --dart-define=RAJU_DEMO=true
    exit
  fi
  sleep 1
done
echo "Raju API did not start on port 8000." >&2
exit 1
