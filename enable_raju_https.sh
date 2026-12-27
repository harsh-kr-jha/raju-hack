#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
  printf 'Usage: bash enable_raju_https.sh STATIC_IP SSH_KEY\n' >&2
  exit 2
fi
instance_ip=$1
ssh_key=$2
[[ $instance_ip =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || {
  printf 'Enter the Lightsail static IPv4 address.\n' >&2
  exit 2
}
read -r -p 'Email for the Let’s Encrypt certificate account: ' contact_email
[[ $contact_email =~ ^[[:alnum:]_.%+-]+@[[:alnum:].-]+\.[[:alpha:]]+$ ]] || {
  printf 'Enter a valid email address.\n' >&2
  exit 2
}

ssh -o IdentitiesOnly=yes -o ConnectTimeout=10 -i "$ssh_key" "ubuntu@$instance_ip" \
  bash -s -- "$instance_ip" "$contact_email" <<'REMOTE'
set -euo pipefail
instance_ip=$1
contact_email=$2
site=/etc/nginx/sites-available/raju-ip
webroot=/var/www/raju-acme
certbot=/opt/raju-certbot/bin/certbot
cert_dir=/etc/letsencrypt-raju/live/raju-ip

sudo -n install -d -m 0755 "$webroot"
if ! sudo -n test -s "$cert_dir/fullchain.pem"; then
  sudo -n tee "$site" >/dev/null <<NGINX
server {
    listen 80;
    server_name $instance_ip;
    location ^~ /.well-known/acme-challenge/ {
        root $webroot;
    }
    location / {
        return 404;
    }
}
NGINX
  sudo -n ln -sfn "$site" /etc/nginx/sites-enabled/raju-ip
  sudo -n nginx -t
  sudo -n systemctl reload nginx
fi

if ! sudo -n test -x "$certbot"; then
  sudo -n python3 -m venv /opt/raju-certbot
  sudo -n /opt/raju-certbot/bin/python -m pip install --disable-pip-version-check 'certbot>=5.4,<6'
fi
sudo -n "$certbot" certonly --config-dir /etc/letsencrypt-raju \
  --non-interactive --agree-tos --email "$contact_email" \
  --webroot --webroot-path "$webroot" --preferred-profile shortlived \
  --ip-address "$instance_ip" --cert-name raju-ip --keep-until-expiring

sudo -n tee "$site" >/dev/null <<NGINX
server {
    listen 80;
    server_name $instance_ip;
    location ^~ /.well-known/acme-challenge/ {
        root $webroot;
    }
    location / {
        return 308 https://$instance_ip\$request_uri;
    }
}

server {
    listen 443 ssl;
    server_name $instance_ip;
    ssl_certificate $cert_dir/fullchain.pem;
    ssl_certificate_key $cert_dir/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    client_max_body_size 4m;
    access_log off;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Forwarded-Proto https;
    }
}
NGINX
sudo -n ln -sfn "$site" /etc/nginx/sites-enabled/raju-ip
sudo -n nginx -t
sudo -n systemctl reload nginx

sudo -n tee /etc/systemd/system/raju-certbot.service >/dev/null <<'SERVICE'
[Unit]
Description=Renew the Raju IP certificate
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/opt/raju-certbot/bin/certbot renew --config-dir /etc/letsencrypt-raju --cert-name raju-ip --quiet --deploy-hook "/usr/bin/systemctl reload nginx"
SERVICE

sudo -n tee /etc/systemd/system/raju-certbot.timer >/dev/null <<'TIMER'
[Unit]
Description=Check the Raju IP certificate twice daily

[Timer]
OnCalendar=*-*-* 00,12:00:00
RandomizedDelaySec=25m
Persistent=true

[Install]
WantedBy=timers.target
TIMER
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now raju-certbot.timer
sudo -n "$certbot" renew --config-dir /etc/letsencrypt-raju --cert-name raju-ip --dry-run
REMOTE

status=$(curl --silent --show-error --max-time 12 --output /dev/null --write-out '%{http_code}' \
  "https://$instance_ip/me")
if [[ $status != 401 ]]; then
  printf 'HTTPS responded, but /me returned %s instead of 401.\n' "$status" >&2
  exit 1
fi
printf 'Raju HTTPS is ready at https://%s\n' "$instance_ip"
