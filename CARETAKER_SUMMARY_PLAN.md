# Caretaker summaries and urgent updates

Design proposal for the [fitness companion](FITNESS_COMPANION_PLAN.md). Use the existing Flutter Home, FastAPI, SQLite, Sarvam and Firebase stack. All timing values below are proposed pilot defaults.

## The experience

Home opens with unresolved urgent alerts, followed by a separate card for each parent. Each card shows when the parent last shared an update, the most important change, and **Read summary**, **Update now** and **Call**. A home-wide refresh runs each parent independently. A quiet day for one parent should never bury a request for help from another.

A fictional evening report for Papa, with detailed sharing enabled, might read as follows.

> **Papa · Updated 8 pm · Last check-in 6:15 pm**
>
> At 4:10 Papa said his knee was bothering him and he planned to rest. At 6:15 he said it felt better. He hasn't said whether he went for a walk. Raju cancelled the evening walk prompt after he asked for space.
>
> **This week** · Papa reported walks on three days, compared with two days last week. He mentioned enjoying the company on two outings. The other days are unconfirmed.
>
> **Other goals** · He shared that he had dal and rice for lunch. The evening medicine check is still awaiting a reply.
>
> **When you call** · “Papa, aaj shaam kaisi rahi? Kal saath chalne ka mann hai?”

Each section expands to a dated timeline of permitted reports. Show what changed since the last summary the caretaker actually opened. Keep available the full current picture, earlier context, updates on every shared goal, significant developments outside goals, unresolved questions, Raju's confirmed actions and one optional conversation suggestion. Omit unsupported details. Include the last shared date beside an older fact. Distinguish no reply, an explicit skip, a future intention, a report and a correction.

## Three ways to get an update

| Trigger | Behaviour |
| --- | --- |
| Scheduled | Reuse the Home digest time, initially 8 pm IST. Build one snapshot per parent and send one generic Home notification when new information is available. On quiet days show the last update and coverage. Add a weekly comparison on Sunday. |
| On demand | **Update now** shows the latest valid snapshot immediately, then refreshes changed evidence. Offer today, last seven days, last 30 days and full shared history. Answer scoped follow-ups such as “How have walks gone since last month?” with dates and coverage. Refreshing never contacts the parent or consumes the scheduled digest. |
| Urgent | Open a durable incident and attempt immediate notification to the approved caretaker. This runs independently of digest creation, normal quiet hours and the ordinary wellbeing alert cap, under the parent's urgent-sharing agreement. |

## What can be summarized

The pilot currently shows meal and routine records plus shared goal statuses in [Home](raju_server.py). [Goal updates](raju_goals.py) use a daily limit and compare status codes. Two reports can both say “reported” while describing a significant change. Evaluate the underlying permitted developments.

Add a clear parent-facing preview of the recipient, categories and detail level. Preserve existing sharing choices. Offer **Detailed summaries** for approved topics, including an explicit choice for everyday conversation outside goals. Offer **Urgent contact** separately with a named, verified recipient, a sample alert and an explanation of when it may interrupt quiet hours. Private memory permission and family disclosure have distinct controls. A parent can request a one-time call without enabling routine summaries.

Allow the parent to include earlier chats explicitly with a start date. Otherwise begin detailed coverage at opt-in. Show the coverage start, last processed message time and any pending transcription. Let a parent mark a message private, correct a report or withdraw sharing. Revoke affected snapshots, search entries, queued alerts and device caches. Rebuild from remaining eligible sources. Recheck permissions on generation, delivery, opening and follow-up questions. Explain that a recipient may already have seen a prior update.

## How Raju builds the report

1. **Capture every eligible exchange.** Hook general chat, targeted replies, legacy meal and routine handlers, voice transcripts and quick replies. Include captioned photos only through confirmed descriptions. Process historical opt-in through the same pipeline in resumable batches. Keep uncertain audio pending. Use Raju's preceding question to interpret a reply. Only parent evidence can establish a self-report.
2. **Maintain a private timeline per parent.** Extract dated events with speaker, event time, time received, topic, goal if relevant, current status, source IDs, correction links and permitted detail. Include volunteered changes in daily life, mood, appetite, social contact and barriers even when no goal exists. Resolve references across turns using Raju's existing context tools. Distinguish a caretaker's goal from a parent's actual experience.
3. **Build the family view before calling the summary model.** Project only authorized structured facts and paraphrases. Exclude private messages, raw recordings, raw chat, caretaker notes and other parents' data. Scope queries by authenticated Home, active membership generation, recipient and consent version. A private detail must never influence a family suggestion through a private model context.
4. **Rank by relevance and recency.** First reserve space for open incidents, corrections, commitments and each goal's latest state. Then rank remaining evidence using importance, change from personal baseline, novelty and recency. Start with recency weight 1 today, 0.6 over the preceding six days, 0.25 through day 30 and 0.1 earlier. A new correction supersedes a stale claim regardless of its score. Keep old unresolved issues visible until explicitly resolved. Use event time for trends and received time for newly learned facts.
5. **Compare like periods.** Compute counts and unknowns in SQL from distinct supported days or approved occurrences. Compare seven completed days against the previous seven, show today separately, and label partial coverage. Preserve older daily and weekly summaries with source links for longer questions. Recompute affected periods after edits. Avoid extrapolating from days with missing reports.
6. **Compose and validate.** Give a restricted Sarvam run the authorized timeline and tools to retrieve more detail. Each claim returns evidence IDs. Verify scope, dates, numbers, action receipts and current revisions. Drop unsupported claims. Fall back to dated structured facts if generation fails. Never infer diagnoses, causes or medication adherence from silence.
7. **Publish atomically.** Store a versioned snapshot with the covered message sequence, evidence links and permission version. Coalesce concurrent requests with the same inputs. A late transcript or correction marks the snapshot stale. Display the previous valid snapshot with its timestamp until refreshed. Never serve an obsolete consent version.

### Tools for the family run

| Tool | Result |
| --- | --- |
| `get_shared_timeline` | Dated facts for the current parent, permitted topics and requested period |
| `compare_goal_periods` | Counts, denominators, missing days and supported changes |
| `get_open_items` | Outstanding commitments, requested calls, incident states and unanswered questions |
| `inspect_shared_event` | Authorized context and corrections for an ambiguous event |
| `suggest_conversation` | An optional, low-pressure opening grounded in shareable evidence |
| `finish_summary` | Structured sections with evidence references and coverage |

Use the bounded tool loop in [raju_agent.py](raju_agent.py). The server selects the subject and recipient. A family question can retrieve more shared evidence, with no access to private chat search or schedule mutations. Keep a separate per-recipient read cursor so repeated refreshes do not hide unseen changes.

## Immediate help and serious changes

**Parent controls.** Keep **Call family** and a large **Ask for help now** action available from chat, including when speech recognition fails. The latter starts a contact request immediately. Show who will receive it, dispatch status, a direct call action and a way to correct a mistaken request. For immediate danger, surface a local emergency calling option. Never ask the parent to wait for an app acknowledgement.

**Detection.** Screen inbound text at ingestion and voice as soon as transcription arrives, across all chat paths. Explicit help controls bypass the model queue. Use a dedicated priority worker for contextual interpretation. Evaluate who is affected, whether the event is current, negation, quoted speech, reversals and preceding turns. Use a reviewed safety policy with multilingual examples and clinician review before enabling automatic serious-event classification for families. Keep the model's role to identifying evidence and uncertainty.

| Situation | Response |
| --- | --- |
| Explicit “please call me now” or help button | Create a requested-contact incident immediately. Offer the parent a direct call. |
| Credible current danger under the approved policy, such as a reported fall with inability to get up | Trigger the authorized urgent route immediately, even without a matching goal. Give the caretaker the event time, minimum permitted description, **Call now** and **Acknowledge**. |
| Ambiguous potentially serious message | Surface contact controls, ask one brief clarification when appropriate, and apply the reviewed uncertainty policy. A credible urgent event proceeds without waiting for clarification. |
| Worsening pattern without an immediate danger signal | Use the existing opted-in important update channel or highlight in the next digest. |
| Missed check-in, old story, negated event or someone else's experience | Preserve uncertainty and context. Silence alone cannot establish an emergency. |

**Delivery.** Persist the incident and notification outbox entry together. Use a per-incident identifier, never the parent's daily update key. Merge duplicate reports of one event. A new incident or material deterioration can alert again. Recheck permissions at dispatch. Target the first dispatch attempt within five seconds of a help tap or confirmed detection. Measure transcription and classification latency separately from dispatch.

Use a high-priority, user-visible Android notification with a generic lock-screen message and a deep link into authenticated Home. Keep incident details in the app. Track queued, accepted by provider, device receipt if available, opened, acknowledged and resolved as separate states. An acknowledgement means the caretaker saw it. Resolution requires a separate update. Firebase acceptance alone cannot confirm receipt. See [Android priority](https://firebase.google.com/docs/cloud-messaging/android-message-priority) and [message lifespan](https://firebase.google.com/docs/cloud-messaging/customize-messages/setting-message-lifespan).

**If nobody responds.** Retry transient failures with the same incident ID. Start with one repeat after two minutes without acknowledgement. After five minutes use a separately configured, approved backup contact if available. The current Home has one owner, so the first release must explicitly show when no backup is configured. Handle missing tokens, disabled notifications, offline devices and provider failures as unconfirmed delivery. Tell the parent and keep direct calling available. While offline, show call controls immediately and queue the request with a visible timestamp. Reassess old requests on reconnection. Stop retries after acknowledgement, withdrawal or expiry. Retain unresolved incidents across midnight. A corrected report updates any previously notified caretaker under current permissions.

## Build and verification

1. Add sharing choices, historical coverage and a source-linked event table. Test private messages, revoked sharing, multiple parents and rejoining a Home before enabling detailed reports.
2. Build explicit urgent contact, acknowledgement and retry handling first. Use a dedicated incident outbox because the existing alert worker expires previous-day entries and can mark a missing device as done. Test on two physical Android phones with the screen locked.
3. Deliver the restricted summary tools, deterministic fallback, on-demand API and Flutter cards. Add scheduled generation with the same report builder. Persist snapshot IDs, covered sequence, revision, dates and read cursors. Index evidence by membership, event time and source message.
4. Evaluate contextual urgent detection in shadow mode on fictional Hindi, English and Hinglish conversations. Review misses, false alerts and time to dispatch before live activation. Add backup contacts once verification and separate consent are available.

Proposed routes include `GET /home/members/{target}/summaries/latest`, `POST /home/members/{target}/summaries/refresh`, `POST /home/members/{target}/summaries/ask`, `PUT /me/family-sharing`, `POST /me/help`, `GET /home/incidents` and `POST /home/incidents/{id}/acknowledge`. Refresh returns a snapshot or queued job ID. Validate owner scope and idempotency server-side.

Release tests must exercise a month of history with a correction today, a conversation outside every goal, two parents describing similar events, a late transcript, overlapping refresh and scheduled generation, and consent revocation mid-run. Replay two separate urgent events after the daily update cap, duplicated audio, an incident across midnight, offline and tokenless delivery, and a provider outage. Grade the persisted report, actual notification attempts and what each account can read. Require zero unauthorized facts, fabricated confirmations and duplicate incidents in the release suite.
