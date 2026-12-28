# Raju

Raju is a friendly AI companion for your parent. Ask what to cook, talk about a walk or how you feel, or ask for a short note to bring to the doctor.

With memory on, Raju can draw on past chats. Family members see the updates their parent chooses to share.

[Watch the Raju demo on YouTube](https://youtube.com/shorts/zoEj6ErvHGc)

**Type or speak in 23 languages with live Sarvam**, including Maithili, Santali, Kashmiri, Tamil, and English. Raju translates chat and check-ins into the parent’s chosen language. Bulbul reads them aloud in 11 languages. Other languages can use read-aloud when a compatible Android voice is installed.

## Try the Android demo

Install Python 3.11 or newer, Flutter, and Android Studio. Start an Android emulator. From the repository root, set up and start the local API:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-raju.txt
RAJU_LOCAL=1 .venv/bin/python -m uvicorn raju_server:app --host 127.0.0.1 --port 8000
```

In another terminal, start the app:

```sh
cd raju_app
flutter pub get
flutter run --dart-define=RAJU_DEMO=true
```

1. Choose **Build Home** and sign in with `+15550100101`, create a Home, and invite `+15550100102`. Set lunch to the next minute in India Standard Time and select Hindi or English.
2. Sign out and choose **Enter into a Home** and sign in with `+15550100102`. Accept the invitation and enable reminders and sharing.
3. When the lunch message appears in chat, tap its speaker icon. Type “मैंने दाल चावल खाया” or “I ate dal and rice.” Sign back in as the caretaker to see the shared meal result.

This local flow uses fictional accounts and works without Firebase or a Sarvam key. Android handles read-aloud in offline mode. Use fictional data in both demo modes.

## Try the Sarvam voice flow

Copy [.env.example](.env.example) to `.env` in the repository root and set `SARVAM_API_KEY`. Restart the API in live mode:

```sh
RAJU_LOCAL=1 RAJU_LIVE_SARVAM=1 .venv/bin/python -m uvicorn raju_server:app --host 127.0.0.1 --port 8000
```

Open a fresh Raju message, tap the speaker, then use **Speak** to record and send a reply. For an Android emulator, enable host microphone input under **Extended controls → Microphone**.

Pick a language when inviting a parent, or change it under **Chat → Settings → Chat language**. Try Maithili for translated chat and voice input, or Tamil for Bulbul playback as well. The **Chat languages** list on the homepage shows read-aloud availability by language. App menus are in English or Hindi. The offline demo supports the original English and Hindi flows.

| Sarvam product | Where it fits |
| --- | --- |
| Bulbul v4 Flash (`bulbul:v4-flash`) | Generates MP3 playback in Bengali, English, Gujarati, Hindi, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil, and Telugu. |
| Saaras v4 (`saaras:v4`) | Transcribes the parent’s recorded voice reply in any of the 23 supported languages. |
| Sarvam Translate (`sarvam-translate:v1`) | Translates parent replies for processing and translates Raju’s messages and reminders into the selected language. The original remains available in chat. |
| Sarvam 105B (`sarvam-105b-conversations`) | Interprets replies, handles conversation, and drafts care routines for review. |

The [Sarvam integration](raju_sarvam.py) runs on the Python server and reads the provider key there.

## Verify or build

Run the backend tests from the repository root:

```sh
.venv/bin/python -m unittest
```

See the [runbook](RAJU.md) for goal demos, emulator troubleshooting, and the Firebase-backed family build. See the [care agent architecture](AGENT_ARCHITECTURE.md) for scheduling, consent, and sharing.
