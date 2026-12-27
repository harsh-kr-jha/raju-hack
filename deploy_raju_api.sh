#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 3 ]]; then
  printf 'Usage: bash deploy_raju_api.sh STATIC_IP SSH_KEY FIREBASE_SERVICE_ACCOUNT_JSON\n' >&2
  exit 2
fi

instance_ip=$1
ssh_key=$2
firebase_key=$3
[[ $instance_ip =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || {
  printf 'Enter the Lightsail static IPv4 address.\n' >&2
  exit 2
}

project_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ $ssh_key == /* ]] || ssh_key="$PWD/$ssh_key"
[[ $firebase_key == /* ]] || firebase_key="$PWD/$firebase_key"
chmod 600 "$ssh_key" "$firebase_key"
ssh_options=(-o IdentitiesOnly=yes -o ConnectTimeout=10 -i "$ssh_key")
server="ubuntu@$instance_ip"

upload_dir=$(ssh "${ssh_options[@]}" "$server" 'mktemp -d "$HOME/raju-upload.XXXXXXXX"')
[[ $upload_dir =~ ^/home/ubuntu/raju-upload\.[[:alnum:]]+$ ]] || {
  printf 'Could not create the private upload directory on Ubuntu.\n' >&2
  exit 1
}
trap 'ssh "${ssh_options[@]}" "$server" "rm -f $upload_dir/raju_*.py $upload_dir/requirements-raju.txt $upload_dir/languages.json $upload_dir/firebase.json; rmdir $upload_dir" >/dev/null 2>&1 || true' EXIT

scp "${ssh_options[@]}" "$project_dir"/raju_*.py "$project_dir/requirements-raju.txt" \
  "$project_dir/raju_app/assets/languages.json" "$server:$upload_dir/"
scp "${ssh_options[@]}" "$firebase_key" "$server:$upload_dir/firebase.json"

ssh "${ssh_options[@]}" "$server" bash -s -- "$upload_dir" <<'REMOTE'
set -euo pipefail
upload_dir=$1

sudo -n apt-get update
sudo -n apt-get install -y python3-venv nginx certbot python3-certbot-nginx sqlite3
if ! id raju >/dev/null 2>&1; then
  sudo -n useradd --system --user-group --home-dir /var/lib/raju --shell /usr/sbin/nologin raju
fi
sudo -n install -d -m 0755 /opt/raju/raju_app/assets
sudo -n install -m 0644 "$upload_dir"/raju_*.py "$upload_dir/requirements-raju.txt" /opt/raju/
sudo -n install -m 0644 "$upload_dir/languages.json" /opt/raju/raju_app/assets/
sudo -n install -d -o root -g raju -m 0750 /etc/raju
sudo -n install -o root -g raju -m 0640 "$upload_dir/firebase.json" /etc/raju/firebase.json
rm -f "$upload_dir/firebase.json"

sudo -n python3 -m venv /opt/raju/.venv
sudo -n /opt/raju/.venv/bin/python -m pip install --disable-pip-version-check -r /opt/raju/requirements-raju.txt

sudo -n tee /etc/systemd/system/raju.service >/dev/null <<'SERVICE'
[Unit]
Description=Raju API and reminder workers
Wants=network-online.target
After=network-online.target

[Service]
User=raju
Group=raju
WorkingDirectory=/opt/raju
StateDirectory=raju
StateDirectoryMode=0700
UMask=0077
Environment=RAJU_DB=/var/lib/raju/raju.sqlite3
Environment=GOOGLE_APPLICATION_CREDENTIALS=/etc/raju/firebase.json
EnvironmentFile=-/etc/raju/raju.env
ExecStart=/opt/raju/.venv/bin/python -m uvicorn raju_server:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
SERVICE

sudo -n systemctl daemon-reload
sudo -n systemctl enable raju
sudo -n systemctl restart raju
for attempt in {1..15}; do
  status=$(curl --silent --max-time 2 --output /dev/null --write-out '%{http_code}' \
    http://127.0.0.1:8000/me || true)
  if [[ $status == 401 ]]; then
    printf 'Raju API is running and requires authentication. Configure HTTPS before building the APK.\n'
    exit 0
  fi
  sleep 1
done
sudo -n journalctl -u raju -n 40 --no-pager
exit 1
REMOTE
