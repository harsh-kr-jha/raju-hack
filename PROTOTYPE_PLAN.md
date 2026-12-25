# Raju · Android family pilot

Build one Flutter Android app and one Python server. A son creates a Home, schedules lunch check-ins for his parents and shares the same signed APK with both. Each parent signs in with their own phone number and lands in a private conversation with Raju. The son gets one evening update covering the parents who chose to share.

This replaces the WhatsApp pilot. All conversations, reminders and summaries live in Raju. The existing WhatsApp script and [runbook](WHATSAPP.md) describe the previous experiment. The new app and server have no Meta dependency.

**First pilot** — One consenting family, two parents, seven days. Start with one daily lunch check-in per parent and one evening digest per Home. Test whether parents can join, reply and correct an entry independently, and whether the update helps their son.

## One APK, two ways in

The first screen offers a language choice and two large actions. Show **Care Taker** with “I look after someone” and **Care Receiver** with “I get reminders”. Remember the verified session and open the right screen directly on later launches.

### Care Taker · set up the family

1. Verify the son's phone by SMS code, enter his name, create a named Home and confirm the timezone (default Asia/Kolkata).
2. Add each parent by name, relationship, mobile number (default +91), preferred language and lunch time. Allow an optional short note for the son. Show the next scheduled date and time. Choose one evening digest time, preferably after both lunches.
3. Save a pending invitation for each number. **Share Raju** opens the Android share sheet with the signed APK and a short installation message in the parent's language. Also offer a copyable HTTPS download link for channels that block APKs. The same build works for every family. Keep invitations, phone numbers and credentials out of the APK and link.
4. Land on **Home**. Each parent card shows invitation state, schedule, next reminder and, when shared, today's lunch result. Tap a card to edit the schedule, pause or resume it, or cancel a pending invitation. Correct a pending number by revoking the old invitation and issuing a new one. A linked parent's identity requires a fresh invitation and acceptance to replace.
5. Show **Evening update** below the cards. Tapping its notification opens the dated summary. The son sees only permitted results. Raw chats, recordings, photos and transcripts stay private to each parent.

### Care Receiver · join once, then open straight to chat

1. Install the APK, choose **Care Receiver**, enter the invited number and verify the SMS code. Offer resend and edit-number actions. Use a phone keypad and support code autofill. A returning parent can recover their membership on reinstall by verifying again.
2. The server matches the verified number to one pending invitation. Show the inviter's name, Home, proposed schedule and language. Let the parent accept or decline. With no match, show “Ask your family to check the number they added” and a retry action. Never create an unrelated Home automatically.
3. Explain what Raju stores, how it processes replies and exactly what the son can see. Offer independent switches for reminders and sharing meal summaries. Show a sample summary before enabling sharing. Ask for notification permission when reminders are enabled.
4. Open **Raju**, the parent's Home screen. Start with a brief greeting and a way to try a voice note. Tapping a reminder opens the relevant question. A single settings menu provides language, reminder controls, sharing, leave Home and sign out.

## The parent's conversation

Use a familiar messaging layout with Raju's own avatar, colours and typography. Keep a single thread visible, with large high-contrast text, generous tap targets, labelled icons and support for Android text scaling and screen readers.

| Area | Behaviour |
| --- | --- |
| Header | Raju's name, an easy-to-find read-aloud control and settings. |
| Conversation | Incoming prompts on the left, the parent's replies on the right, date separators, timestamps and visible sending, sent or retry states. Tap the speaker on a prompt to hear it in the chosen language. |
| Composer | Always-visible text field, send action, camera/gallery and a large microphone. Tap to record, tap to stop, listen back, then send or discard. Ask for microphone or camera access on first use. |
| Quick replies | Offer “Not yet” and “Skipped lunch” under the question. After a report, offer “Correct this” so the parent can fix it in their own words. |

Start with Hindi and English, including mixed-language replies. The proposed voice experience is asynchronous voice notes plus spoken playback. Test Hindi playback on the family's devices. Keep text available if audio or permissions fail.

### A day in one Home

- **1:00 pm** — Raju asks Mum, “आज दोपहर के खाने में क्या खाया? लिखकर, बोलकर या फोटो भेजकर बताइए।” She says “अभी नहीं, थोड़ी देर में खाऊँगी।” Record **not yet** and leave today's check-in open.
- **1:30 pm** — Dad gets his own prompt. A photo alone prompts “क्या आपने ये खाया?” Confirm what he ate before recording it. If the image is unclear, ask him to name the food by text or voice.
- **2:00 pm** — Mum sends “मैंने दाल चावल खाया।” Raju confirms the reported meal in Hindi. A correction updates the same check-in. Keep at most one automatic clarification per check-in.
- **8:00 pm** — If both share and Dad's photo is still unconfirmed, show “Mum reported dal and rice. Dad’s lunch is unconfirmed.” A late correction updates the dated view without a second digest notification.

Keep **ate**, **explicitly skipped**, **not yet**, **unclear** and **no reply** distinct. Silence never implies a skipped meal. Show a processing failure as pending review or retry, never as silence. Only attach a reply to its intended check-in. Ask which day it belongs to if ambiguous. Greetings, practice recordings and settings commands stay out of meal history.

## App and server

| Component | Proposed pilot implementation |
| --- | --- |
| Flutter Android | One app with role-based navigation, local chat cache and pending-send queue scoped to the signed-in account. Fetch changes on launch, resume and notification tap. Poll for updates while the chat is open. Clear private cached data on sign-out or loss of access. |
| Identity | Start with Firebase Phone Auth. The server verifies the ID token and derives the phone and user ID from it. Normalize invited numbers to E.164. Enforce one active Home per parent in this pilot. A role selected on the device grants no access by itself. |
| Backend | FastAPI over HTTPS, one Python process and persistent SQLite storage. Keep a durable job table for reminders, media processing, replies and digests. Run the worker on the same host for the pilot. |
| Notifications | Use Firebase Cloud Messaging for reminder and digest alerts. Persist the message first. Use generic lock-screen text and fetch the content after authorization. Refresh device tokens and remove stale ones. Show missed prompts in the app even when push is disabled or delayed. |
| Speech and meals | Extract the Sarvam classification logic from [server.py](server.py) and test it independently. Transcribe voice on the server. Try Android text-to-speech for playback. Evaluate photo recognition on sample meals and support a caption or voice fallback. Keep service keys on the server. |
| Android release | Produce a versioned, signed release APK. Keep the signing key backed up privately and use the same package ID and signing key for updates. Provide a stable HTTPS download page with version, install steps and support contact. Test installation, updates and real SMS sign-in on sideloaded builds. |

### Data and API boundaries

- **Accounts and Homes** — Store accounts, devices, Homes, memberships, invitations and timestamped consent choices. Verify the caller's membership and role for every read and write. Claim an unexpired invitation once, atomically, using its verified phone number. A second device signing in must resolve to the same membership.
- **Scheduling** — Store per-parent schedules and Home digest time as local times with timezone. Store due instants in UTC. Enforce one check-in per member, meal and local date and one digest per Home and local date. Recalculate pending jobs after edits. Skip stale reminders after downtime and avoid repeating a prompt already sent that day.
- **Chat** — Store private threads, messages, attachment references and check-in results. Queue outgoing replies offline with a client-generated ID. Deduplicate retries on the server. Keep the original check-in ID through upload and processing. Validate structured model output and let server rules choose the next action. A late transcription must never overwrite a newer correction.
- **Sharing** — Build digests from structured results. Recheck sharing at generation, notification and read time. Omit private members' meal details and response status. If nobody shares, skip the digest. A parent can revoke sharing or stop reminders independently. Honour STOP and बंद करो immediately, cancel queued reminders and prevent the son from overriding a parent's opt-out.
- **Privacy** — Restrict media access to its owner and processing worker. Explain retention before the pilot, delete temporary uploads after processing and purge pilot data at the agreed end date. Explain when a recording or photo is no longer available to replay. Keep message content out of logs. Confirm processor terms before sending real family data.

| App action | Proposed server endpoints |
| --- | --- |
| Resume session and register notifications | `GET /me`, `PUT /devices/{id}` |
| Create Home and invite parents | `POST /homes`, `GET /homes/{id}`, `POST /homes/{id}/invites`, `DELETE /invites/{id}` |
| Join and control permissions | `GET /me/invites`, `POST /invites/{id}/respond`, `PATCH /me/consents`, `DELETE /me/membership` |
| Edit schedules and digest time | `PUT /members/{id}/schedule`, `PATCH /homes/{id}` |
| Read and reply to Raju | `GET /me/messages?after=…`, `POST /me/messages` with text or media and an optional reply target |
| Read a family update | `GET /homes/{id}/digests/{date}` |

## Build order and acceptance checks

1. **Prove the installation and join flow first.** Build a signed Flutter APK and minimal identity and Home API. On two physical Android phones, create a Home, share the APK, install it, verify an Indian number and join the right Home. Verify that an unrelated number, revoked invitation or forwarded APK cannot reveal the family. Update the APK and reopen the session.
2. **Complete one text check-in.** Add schedules, durable jobs, notifications, the private chat and evening summary. Simulate a day with two parents and a second unrelated Home. Check timezone handling, schedule edits, opt-outs, isolation and one digest with only one parent sharing. Test a locked phone and denied notifications.
3. **Make talking and photos work.** Test Hindi, English and mixed speech, playback, photo confirmation, corrections, denied permissions, interrupted uploads, duplicate sends and server restarts. Verify that a retry produces one meal record.
4. **Run the seven-day pilot.** Start with fictional meals before using family data. Observe installation and first reply without coaching. Track prompts created, opened and answered, retries, missed or duplicate reminders, corrections, inaccurate summaries and SMS, hosting and model costs. Review up to 14 prompts and seven digests with the family.

**Pilot scope** — Android APK distribution, lunch and one evening digest. The schedule model can later support breakfast, dinner and other routines. Defer live calls, nutrition estimates, medical advice, custom forms, iOS and public store distribution until the family can use the daily loop independently.

## Condition notes and care routines

Let the Care Taker add multiple condition notes to each parent. A condition can have several routines or none. Keep the condition description, approved actions, schedule and recorded results separate. The agent can interpret a note and the relevant parts of the parent's conversation to draft routines or spot that a draft needs a question answered.

For “constipation, remind about isabgol at night and confirm”, draft a reminder and one confirmation question. Ask the Care Taker to choose the time and days, how long to wait for an answer and whether to send a single follow-up or include an unanswered check-in in the digest. Show the proposed message, frequency and recipient before activation. The parent can accept the reminders and decide which results are shared. Treat any increase in frequency as a proposal for review. Use the stated care instructions as supplied.

Give the agent permission to draft a schedule or a question, interpret a reply, ask one clarification within an approved routine, and propose a change. The server validates every action against the household, condition and approved routine. A durable scheduler delivers only approved jobs. Store explicit completion, not yet, declined, unclear and no reply separately. Keep the job and event history for review, deduplicate by routine and occurrence, and use the latest confirmed version after corrections. Coach the agent to request clarification about conflicting plans and to surface out-of-scope questions to a human using an approved sharing rule.
