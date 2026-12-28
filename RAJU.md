# Run Raju

Raju is an Android Flutter app with a Python API and one SQLite database. The demo runs on your Mac and uses fictional phone numbers. The family build uses Firebase for phone verification and alerts, Sarvam for meal text and voice, and your own HTTPS server for chat and scheduling.

## Demo on Mac

Install Flutter and Android Studio, set up an Android emulator and run `flutter doctor`. The repository includes the Android wrapper. If you are working from a copy without `raju_app/android`, run `python3 raju_app/setup_android.py` once. Install the app dependencies in `raju_app`.

```sh
cd raju_app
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

1. Choose **Build Home** and use `+15550100101`. Create a Home and add a parent with `+15550100102`. Choose the current India time for lunch and an evening update a couple of minutes later.
2. Sign out, then choose **Enter into a Home** and use `+15550100102`. Choose **Join and share** or **Join with chat private**. The app remembers either answer when you sign in again.
3. The lunch prompt appears in chat at the next scheduler pass. Send “I ate dal and rice” or “मैंने दाल चावल खाया”. The demo recognizes these phrases and the quick replies without calling Sarvam.
4. Return to the caretaker account to see today's shared result. If the parent opted in, choose **Read shared chat** in that parent's menu to see their chat and open photos and voice notes sent while sharing was on. The evening update appears once its scheduled time passes. Use `+15550100103` for a second parent and `+15550100104` for a separate Home.

The emulator uses `10.0.2.2:8000` to reach the Mac. For a USB connected phone, use `adb reverse tcp:8000 tcp:8000` and `--dart-define=RAJU_API=http://127.0.0.1:8000`. Keep demo mode bound to loopback and use fictional data. The demo accepts only its four fixed identities and uses a separate database. Once your emulator is running, `bash run_raju_mac.sh` starts the local server and opens the app.

### Try the care goals agent

1. In the family home, open a parent’s **Care goals** and tap **Add a goal**. Describe a fictional situation and review Raju’s suggestions. For an adaptive goal you can accept or edit the suggested window and question limit. For a fixed reminder, confirm the instructions, their source and the time before sending for approval. For a live demo, choose a window that starts soon.
2. On the parent’s phone, open **Care goals** and accept the goal. Choose whether to share its status. In chat, use **Chat with Raju** and report a fictional meal before the window starts. The agent can save the report early and skip the scheduled question.
3. Try a medicine or supplement goal with fictional approved instructions, their source, and a fixed time. The reminder runs at the approved time with the scheduler even when Sarvam is unavailable. You can answer the confirmation by text or voice.
4. Add a physical wellbeing, mood, or unexpected changes goal. The parent decides which statuses their family can see. In the family Home, **Shared goal updates** shows the current goal results and questions to ask on the next call where available.
5. Test a goal pause, a sharing change, and a restart. Pausing or declining invalidates queued actions. **Call my family** opens the Android dialer for a parent-initiated call. A shared wellbeing goal approved for important updates can also include an explicit request for family contact.

For the scheduler, data model and policy boundaries, see [the care agent architecture](AGENT_ARCHITECTURE.md).

### Try a care routine

1. In the family home, open a parent's **Care plan** and add a condition with a fictional care instruction, such as “Remind Mum to check her diary and ask if she did it.” Repeat to add a second condition.
2. Review the routine. In live mode, Sarvam suggests a reminder, a reminder with a confirmation question, or a confirmation with one follow-up. Choose one or more daily times in IST, edit the suggestion, and send it for the parent's approval. For a quick demo, choose a time a few minutes ahead. The offline demo provides blank drafts for you to fill.
3. Switch to **Enter into a Home** and open **Care routines** from chat. Accept the routine before the scheduled time. Enable summary sharing if you want the result to appear on the caretaker side.
4. When a single question is open, use a quick answer, type and send with the keyboard, or tap **Speak** to record and send. If several questions are open, choose which one to answer. A scheduled follow-up asks for confirmation again if the answer is still outstanding.
5. Return to the caretaker Home to see the shared result. An active routine can be paused. Editing its message or schedule sends the revised version back to the parent for approval.

### Try live Sarvam on the emulator

Put `SARVAM_API_KEY` in the project's `.env` or export it in your terminal. With the emulator running, start the same demo with live processing enabled.

```sh
RAJU_LIVE_SARVAM=1 bash run_raju_mac.sh
```

Use fictional notes and replies. [Sarvam Chat Completions V2](https://docs.sarvam.ai/api/token-factory/chat-completions) drafts care routines from caretaker notes and interprets text replies. [Saaras v4](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe) transcribes voice. Quick replies are handled locally. Tap the speaker on a Raju message to try [Bulbul v4 Flash](https://docs.sarvam.ai/api-reference/text-to-speech/convert), with Android text-to-speech as the fallback. This mode sends text and audio to Sarvam and can use API credits. The key stays on the server.

The live chat accepts typed and recorded replies in 22 Indian languages and English. Change the parent’s language in **Chat → Settings → Chat language**. [Sarvam Translate](https://docs.sarvam.ai/api-reference/text/translate-text) converts incoming text for processing and localizes chat messages and reminders. Tap **View original** to see the source message. The homepage lists the 11 Bulbul languages and shows where read-aloud needs a compatible Android voice.

To try the fitness companion, create and accept a walking goal with a check-in window. Open **Chat → Settings → Memory** and turn on **Remember our chats** if you want Raju to look up older turns. Tell Raju that you enjoy walking with a friend. Later, say you are thinking of going out, then explain that your plans changed. Use a fictional walk report before a scheduled check and see whether the redundant prompt is withdrawn. Settings also shows saved details and lets you forget them. To correct a detail, tell Raju in chat.

The live worker uses Sarvam for conversation and optional check-in decisions. It can search eligible history, inspect progress and use current reports to revise the queue. Medicine reminders still use their approved times. The local demo uses its offline responses when live mode is off.

Replay the companion scenarios using the existing fake clock and a stubbed provider.

```sh
.venv/bin/python -m unittest
```

See [the fitness companion plan](FITNESS_COMPANION_PLAN.md) for the rest of the pilot and live evaluation design.

For a microphone check on Medium Phone, open the emulator’s **Extended controls → Microphone** and enable **Virtual microphone uses host audio input**. Allow the emulator to use the microphone in macOS when prompted, and allow microphone access for Raju in Android. Record a short note and play back the preview before sending. If the preview is quiet, check the host input and Android media volume. If it sounds clear and no transcript appears, confirm the demo is running with live Sarvam. [Android Emulator microphone setup](https://developer.android.com/studio/run/emulator-extended-controls#microphone)

## Prepare the family build

For the public HTTPS API and a signed APK, see [Deploy Raju on AWS and install it on Android](DEPLOY_RAJU.md).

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

The first successful SMS verification creates the Firebase account. After adding a parent by phone, use **Share invitation** in that parent's menu. The parent signs in with the same number and sees the Home name and the recipient's phone number before choosing what to share.

Raju saves the answer for the active Home membership. Parents can update full chat access and conversation summaries under **Chat → Settings → Family sharing**, and meal sharing in **Settings**. Raju retains a copy of photos and voice notes sent while full chat sharing is on. Turning off full chat sharing removes the caretaker's access and deletes those attachment copies. Raju cannot restore attachments from before sharing was enabled.

## Pilot behavior

The scheduler creates one lunch prompt per parent per day and one care prompt per approved time in India time. It can recover a reminder for up to two hours after its due time. A reminder appears in chat even when notifications are disabled. The caretaker can enable evening alerts from Home. Parent reminders are announced using generic notification text.

The parent can preview a voice recording before sending. Server uploads are cleared after processing. A photo asks for a caption or voice confirmation. Meal summaries use the latest reply, distinguish silence from skipping a meal and respect current sharing permissions. The chat keeps one failed outgoing reply available to retry while it is open.
