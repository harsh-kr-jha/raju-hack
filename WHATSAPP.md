# First WhatsApp lunch test

Use one consenting tester, ideally your own phone first. This is a single manual exchange. Keep the computer awake and both terminals running.

1. Follow [Meta's Cloud API quickstart](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started). Create a developer app with WhatsApp, select the test sender, and add and verify the recipient. Use the phone number ID, not the account ID.
2. Append these settings to the existing local `.env` file. Keep the Sarvam key. Get the app secret from app settings. Generate your own webhook verification token with `openssl rand -hex 32`. Keep these values private.

       WA_PHONE_ID=...
       WA_TOKEN=...
       WA_APP_SECRET=...
       WA_VERIFY_TOKEN=...

3. In this folder run `.venv/bin/python server.py serve`. In a second terminal run `cloudflared tunnel --url http://127.0.0.1:8000`.
4. In Meta's WhatsApp webhook settings use the printed HTTPS URL followed by `/webhook` and the same verification token. Subscribe to **messages** for the test account. Update the callback when the tunnel address changes. Refresh the temporary access token and restart the server when it expires.
5. In a third terminal run `.venv/bin/python server.py start 91XXXXXXXXXX` with the verified number, digits only. The server sends the hello_world template. Reply **Hi** to trigger the lunch question. The first reply is only the handshake. Then text **मैंने दाल चावल खाया**. Use fictional meals until processor terms and consent are settled.
6. After a few seconds run `.venv/bin/python server.py show`. Expect an active contact, a greeting and a meal row with status ate and food names. STOP disables future processing for that number. Other text after the handshake is treated as lunch input until STOP. Photos and voice are ignored.

The local meals.sqlite3 file includes phone numbers and original text. Only the meal text goes to Sarvam. A failed classification stays saved as failed after three attempts. A contact stuck in sending means delivery needs manual checking before retrying. To repeat the entire test, stop the server and move the database to a new private filename. Respect previous opt-outs.

Offline check using simulated providers and a temporary database — `.venv/bin/python -m unittest test_server`.
