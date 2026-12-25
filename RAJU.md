# Run Raju

Raju is an Android Flutter app with a Python API and one SQLite database. The demo runs on your Mac and uses fictional phone numbers. The family build uses Firebase for phone verification and alerts, Sarvam for meal text and voice, and your own HTTPS server for chat and scheduling.

## Demo on Mac

Install Flutter and Android Studio, set up an Android emulator and run `flutter doctor`. Generate the Android wrapper once and install the app dependencies.

```sh
cd raju_app
python3 setup_android.py
flutter pub get
```

From the project root, start the API in a second terminal.

```sh
.venv/bin/python -m pip install -r requirements-raju.txt
RAJU_LOCAL=1 .venv/bin/python -m uvicorn raju_server:app --host 127.0.0.1 --port 8000
```

In the app terminal, boot the emulator and run the demo.

```sh
flutter run --dart-define=RAJU_DEMO=true
```

1. Choose **Care Taker** and use `+15550100101`. Create a Home and add a parent with `+15550100102`. Choose the current India time for lunch and an evening update a couple of minutes later.
2. Sign out, then choose **Care Receiver** and use `+15550100102`. Accept the invitation and enable reminders and sharing.
3. The lunch prompt appears in chat at the next scheduler pass. Send “I ate dal and rice” or “मैंने दाल चावल खाया”. The demo recognizes these phrases and the quick replies without calling Sarvam.
4. Return to the caretaker account to see today's shared result. The evening update appears once its scheduled time passes. Use `+15550100103` for a second parent and `+15550100104` for a separate Home.

The emulator uses `10.0.2.2:8000` to reach the Mac. For a USB connected phone, use `adb reverse tcp:8000 tcp:8000` and `--dart-define=RAJU_API=http://127.0.0.1:8000`. Keep demo mode bound to loopback and use fictional data. The demo accepts only its four fixed identities and uses a separate database. Once your emulator is running, `bash run_raju_mac.sh` starts the local server and opens the app.

### Try a care routine

1. As **Care Taker**, open a parent's **Care plan** and add a condition with a fictional care instruction, such as “Remind Mum to check her diary and ask if she did it.” Repeat to add a second condition.
2. Review the routine. Choose one or more daily times in IST and optionally one follow-up, then send it for the parent's approval. For a quick demo, choose a time a few minutes ahead. The offline demo provides blank drafts for you to fill.
3. Switch to **Care Receiver** and open **Care routines** from chat. Accept the routine before the scheduled time. Enable summary sharing if you want the result to appear on the caretaker side.
4. When the question appears, select it before replying. Use **Done**, **Not yet**, or **Skipped**, or send a text or voice reply. A scheduled follow-up asks for confirmation again if the answer is still outstanding.
5. Return to the caretaker Home to see the shared result. An active routine can be paused. Editing its message or schedule sends the revised version back to the parent for approval.

### Try live Sarvam on the emulator

Put `SARVAM_API_KEY` in the project's `.env` or export it in your terminal. With the emulator running, start the same demo with live processing enabled.

```sh
RAJU_LIVE_SARVAM=1 bash run_raju_mac.sh
```

Use fictional notes and replies. [Sarvam Chat Completions V2](https://docs.sarvam.ai/api/token-factory/chat-completions) drafts care routines from caretaker notes and interprets text replies. [Saaras v4](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) transcribes voice. Quick replies are handled locally. Tap the speaker on a Raju message to try [Bulbul v4 Flash](https://docs.sarvam.ai/api-reference/text-to-speech/convert), with Android text-to-speech as the fallback. This mode sends text and audio to Sarvam and can use API credits. The key stays on the server.

## Prepare the family build

1. Register Android app `in.raju.raju` in Firebase. Put its `google-services.json` in `raju_app/android/app/`. Enable Phone sign-in and allow India in the SMS regions. Add the SHA-1 and SHA-256 fingerprints of the APK signing certificate. Use Firebase's fictional test numbers before sending real SMS. See [Firebase Phone Auth](https://firebase.google.com/docs/auth/flutter/phone-auth).
2. Run the API behind HTTPS on a host with persistent storage. Set `GOOGLE_APPLICATION_CREDENTIALS` to a service account file on that host, `RAJU_DB` to the database path and `SARVAM_API_KEY` in the environment or the existing local `.env`. Run Uvicorn with one worker and leave `RAJU_LOCAL` unset. Enable FCM for the Firebase project. Configure the HTTPS proxy to accept a request body of up to 4 MiB. The app sends a compressed photo or a voice note capped at 25 seconds.
3. Create and back up a release signing key. Add `storeFile` (absolute path), `storePassword`, `keyAlias` and `keyPassword` to `raju_app/android/key.properties`. See [Flutter's Android signing instructions](https://docs.flutter.dev/deployment/android#sign-the-app).
4. Build a universal release APK.

```sh
cd raju_app
flutter build apk --release --dart-define=RAJU_API=https://YOUR-RAJU-HOST
```

The APK is at `raju_app/build/app/outputs/flutter-apk/app-release.apk`. Install it on the caretaker's phone. **Share Raju** shares that build from the app. You can also host the APK and pass `--dart-define=RAJU_APK_URL=https://YOUR-DOWNLOAD-LINK` to display a download-link action. Phones may need permission to install from the app used to open the file. Use the same package name and signing key for future updates.

Use two physical Android phones to check sideloaded sign-in, notification delivery, microphone permissions, voice playback, photo selection and signing an upgrade. Each family member can decline sharing, stop reminders, or leave. Leaving deletes that member's chat and meal entries. Keep service credentials and the signing key outside the APK and repository.

## Pilot behavior

The scheduler creates one lunch prompt per parent per day and one care prompt per approved time in India time. It can recover a reminder for up to two hours after its due time. A reminder appears in chat even when notifications are disabled. The caretaker can enable evening alerts from Home. Parent reminders are announced using generic notification text.

The parent can preview a voice recording before sending. Server uploads are cleared after processing. A photo asks for a caption or voice confirmation. Meal summaries use the latest reply, distinguish silence from skipping a meal and respect current sharing permissions. The chat keeps one failed outgoing reply available to retry while it is open.
