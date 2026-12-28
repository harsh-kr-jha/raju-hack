# Deploy Raju on AWS and install it on Android

## 1. Choose the hosting plan

Use one **Amazon Lightsail Linux/Unix instance in Mumbai**, with **Ubuntu 24.04 LTS, OS Only, dual-stack**. Start with the **$5/month, 512 MB** bundle for a small family pilot. It includes the server, public IPv4 and disk. If it runs out of memory, use the **$7/month, 1 GB** bundle. Raju uses one Uvicorn worker, background threads for reminders, and SQLite on the instance's disk. A single instance runs all three. [Lightsail pricing](https://aws.amazon.com/lightsail/pricing/)

Check **AWS Billing → Credits** before creating the instance. Eligible new accounts can apply AWS Free Tier credits. AWS retired the old short-term Lightsail trial for new customers. Plan for the bundle price after your credits expire, plus applicable tax and any optional backups or overages. Set a monthly AWS Budget alert at **$5** or **$7**, matching your bundle. Alerts report spend and do not stop the server. [Lightsail billing and trials](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html) · [AWS Free Tier](https://aws.amazon.com/free/free-tier-faqs/) · [AWS Budgets](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html)

Use an existing DNS name such as `raju-api.your-domain.com`, or claim a free Duck DNS hostname. The DNS name points to the server's static IPv4 and gets a free Let's Encrypt certificate. Leave `SARVAM_API_KEY` unset for the first test to avoid model charges. SMS sign-in, invitations and sharing can be tested independently of Sarvam. Live transcription, model-generated summaries and conversation features need a Sarvam key. [Duck DNS](https://www.duckdns.org/about.jsp) · [Certbot for Nginx](https://certbot.eff.org/instructions?os=snap&ws=nginx)

## 2. Create Firebase and register the app

1. Open [Firebase Console](https://console.firebase.google.com/), choose **Create a project**, and name it **Raju**. Analytics is optional. Raju stores app data in SQLite and uses Firebase for Authentication and Cloud Messaging.
2. In **Project settings → General → Your apps**, register an **Android** app with package name `in.raju.raju`.
3. Create a signing key on your Mac once. Keep the same key for future updates. If you already signed a pilot release, use that key.

   ```sh
   keytool -genkeypair -v -keystore ~/raju-release.jks -storetype JKS \
     -keyalg RSA -keysize 2048 -validity 10000 -alias raju
   keytool -list -v -keystore ~/raju-release.jks -alias raju
   ```

   Add both **SHA-1** and **SHA-256** from the output to the Android app in **Project settings → General → Your apps → Add fingerprint**. SHA-1 supports the reCAPTCHA fallback, which can be used with a sideloaded APK. SHA-256 supports Play Integrity. [Firebase Android phone authentication](https://firebase.google.com/docs/auth/android/phone-auth) · [Flutter Android signing](https://docs.flutter.dev/deployment/android#sign-the-app)

4. Download the Android app's `google-services.json` and save it at `raju_app/android/app/google-services.json`. The existing Gradle configuration loads it. In `raju_app/android/key.properties`, enter the following and replace the placeholders with your values.

   ```properties
   storeFile=/absolute/path/to/raju-release.jks
   storePassword=YOUR_KEYSTORE_PASSWORD
   keyAlias=raju
   keyPassword=YOUR_KEY_PASSWORD
   ```

   Keep the keystore and passwords private and backed up. [Firebase Android setup](https://firebase.google.com/docs/android/setup)

5. In **Authentication → Get started → Sign-in method**, enable **Phone**. In **Authentication → Settings → SMS region policy**, allow **India** for real `+91` numbers. For an initial test, add two fictional E.164 numbers and different six-digit codes under **Phone numbers for testing** in the Phone provider settings. Enter those codes manually in the app. Firebase sends no SMS for these numbers. Remove the test numbers and test accounts before inviting real families. [Firebase Android phone authentication](https://firebase.google.com/docs/auth/android/phone-auth)
6. For real SMS, link a Google Cloud Billing account and use the **Blaze** plan. Firebase requires Blaze for sending verification SMS. Google's published phone-auth pricing lists **$0.07 per India SMS** and says the first **10 sent per day** are unbilled. Set a Google Cloud billing alert as well as the AWS one. [Firebase Authentication limits](https://firebase.google.com/docs/auth/limits) · [Google phone-auth pricing](https://cloud.google.com/identity-platform/pricing)
7. In **Project settings → Cloud Messaging**, verify **Firebase Cloud Messaging API (V1)** is enabled. In the [Google Cloud console](https://console.cloud.google.com/) with the same project selected, go to **IAM & Admin → Service Accounts**. Create `raju-server`, grant it **Firebase Cloud Messaging API Admin**, and under **Keys → Add key → Create new key**, generate a **JSON** key. Store it privately as `raju-service-account.json` for the next step. This is the server credential. Only `google-services.json` goes into the Android project. If your Google Cloud organization blocks service account keys, ask its admin for an approved credential method. [FCM access control](https://firebase.google.com/docs/cloud-messaging/control-access) · [Admin SDK credentials](https://firebase.google.com/docs/admin/setup)

## 3. Launch Lightsail and upload the API

1. In [Lightsail](https://lightsail.aws.amazon.com/), create the Mumbai instance using the plan in step 1. In **Networking**, create and attach a static IPv4 address. Allow inbound TCP **80** and **443**. Restrict TCP **22** to your current public IP for the upload. Keep port **8000** private. Point the DNS **A** record or Duck DNS hostname at the static IPv4. [Create a Lightsail static IP](https://docs.aws.amazon.com/lightsail/latest/userguide/lightsail-create-static-ip.html)
2. Download the instance's Lightsail SSH key for the Mumbai region or use the key selected when creating the instance. On your Mac, from the Raju project root, set these variables to your real values and upload the API and credentials. The upload includes the shared language catalog used at Python startup.

   ```sh
   RAJU_IP=YOUR_LIGHTSAIL_STATIC_IP
   RAJU_SSH_KEY=/absolute/path/to/lightsail-key.pem
   RAJU_FIREBASE_KEY=/absolute/path/to/raju-service-account.json

   chmod 600 "$RAJU_SSH_KEY" "$RAJU_FIREBASE_KEY"
   ssh -i "$RAJU_SSH_KEY" "ubuntu@$RAJU_IP" \
     'install -d -m 0700 ~/raju-upload'
   scp -i "$RAJU_SSH_KEY" raju_*.py requirements-raju.txt \
     raju_app/assets/languages.json "ubuntu@$RAJU_IP:~/raju-upload/"
   scp -i "$RAJU_SSH_KEY" "$RAJU_FIREBASE_KEY" \
     "ubuntu@$RAJU_IP:~/raju-upload/raju-service-account.json"
   ssh -i "$RAJU_SSH_KEY" "ubuntu@$RAJU_IP"
   ```

3. In the Ubuntu SSH session, install the API. The dedicated service user can read the Firebase key and write its database. Restrict access to the uploaded key and remove the temporary server copy once installed.

   ```sh
   sudo apt-get update
   sudo apt-get install -y python3-venv nginx certbot python3-certbot-nginx sqlite3
   sudo useradd --system --user-group --home-dir /var/lib/raju \
     --shell /usr/sbin/nologin raju
   sudo install -d -m 0755 /opt/raju/raju_app/assets
   sudo install -m 0644 ~/raju-upload/raju_*.py ~/raju-upload/requirements-raju.txt /opt/raju/
   sudo install -m 0644 ~/raju-upload/languages.json /opt/raju/raju_app/assets/
   sudo install -d -o root -g raju -m 0750 /etc/raju
   sudo install -o root -g raju -m 0640 ~/raju-upload/raju-service-account.json \
     /etc/raju/firebase.json
   rm ~/raju-upload/raju-service-account.json
   sudo python3 -m venv /opt/raju/.venv
   sudo /opt/raju/.venv/bin/python -m pip install -r /opt/raju/requirements-raju.txt
   ```

4. Create the service. `StateDirectory` creates the database directory. The service runs without `RAJU_LOCAL`, so it uses verified Firebase accounts.

   ```sh
   sudo tee /etc/systemd/system/raju.service >/dev/null <<'SERVICE'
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
   sudo systemctl daemon-reload
   sudo systemctl enable --now raju
   sudo systemctl status raju --no-pager
   curl -i http://127.0.0.1:8000/me
   ```

   `401 Unauthorized` is the expected response to this unauthenticated smoke test. If the service fails, use `sudo journalctl -u raju -n 80 --no-pager`. To enable Sarvam later, create a root-owned, mode `0600` file at `/etc/raju/raju.env` with `SARVAM_API_KEY=your_key` and restart `raju`.

5. Set up HTTPS. To use the static IPv4 directly, run `bash enable_raju_https.sh STATIC_IP /path/to/lightsail-key.pem` from the Raju project on your Mac. The script installs a free Let's Encrypt IP certificate and starts automatic renewal. Use `https://STATIC_IP` as `RAJU_API` in step 4. Keep TCP 80 and 443 open on Lightsail for certificate renewal and API traffic. [Let's Encrypt IP certificates](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)

   For a DNS name, use the following commands in your Ubuntu SSH session. Replace `raju-api.example.com` with the DNS name that points to Lightsail.

   ```sh
   RAJU_HOST=raju-api.example.com
   sudo tee /etc/nginx/sites-available/raju >/dev/null <<NGINX
   server {
       listen 80;
       server_name ${RAJU_HOST};
       client_max_body_size 4m;
       access_log off;

       location / {
           proxy_pass http://127.0.0.1:8000;
           proxy_set_header Host \$host;
           proxy_set_header X-Forwarded-Proto \$scheme;
       }
   }
   NGINX
   sudo ln -s /etc/nginx/sites-available/raju /etc/nginx/sites-enabled/raju
   sudo nginx -t
   sudo systemctl reload nginx
   sudo certbot --nginx --redirect -d "$RAJU_HOST"
   sudo certbot renew --dry-run
   curl -i "https://$RAJU_HOST/me"
   ```

   The final request should return **401** over a trusted TLS connection. Run the same test from your Mac before building the APK. [Certbot for Nginx](https://certbot.eff.org/instructions?os=snap&ws=nginx)

## 4. Build and test on real phones

On the Mac, build a signed APK with the same HTTPS hostname. Omit the demo flag.

```sh
cd raju_app
flutter pub get
flutter build apk --release --dart-define=RAJU_API=https://raju-api.example.com
```

Install `raju_app/build/app/outputs/flutter-apk/app-release.apk` on two Android phones. You can send the APK directly or install it by USB using `adb install -r`. If a device has an emulator/demo build signed with a different key, Android will require removing that copy before installation. [Install a Flutter APK on Android](https://docs.flutter.dev/deployment/android#install-an-apk-on-a-device)

1. Switch a phone to mobile data. Choose **Build Home** and sign in with the first test number, create a Home, and add the second number under **Parents**.
2. On the other phone, choose **Enter into a Home** and sign in. Verify that the invitation names the recipient. Choose **Join and share**, send a text and photo, and open **Read shared chat** on the caretaker phone.
3. Sign the parent out and back in. Check that the sharing prompt stays dismissed. Turn off full-chat sharing in **Settings → Family sharing**, and check that the caretaker can no longer fetch the chat.
4. Allow Android notification permissions and configure a test reminder to verify FCM. Test real SMS after enabling Blaze and the India region.

Before storing real family data, make an off-instance backup using SQLite's online backup command. Copy the backup over SSH to encrypted storage and check that it can be read. The database contains chat content and shared attachments. For example, on the instance:

```sh
sudo -u raju sqlite3 -cmd '.timeout 5000' /var/lib/raju/raju.sqlite3 \
  ".backup '/var/lib/raju/raju-backup.sqlite3'"
sudo -u raju sqlite3 /var/lib/raju/raju-backup.sqlite3 'PRAGMA quick_check;'
```

On the Mac, from a directory on encrypted storage, stream the checked backup over SSH with restrictive local permissions.

```sh
(
  umask 077
  ssh -i "$RAJU_SSH_KEY" "ubuntu@$RAJU_IP" \
    'sudo cat /var/lib/raju/raju-backup.sqlite3' > "raju-backup-$(date +%F-%H%M%S).sqlite3"
)
```
