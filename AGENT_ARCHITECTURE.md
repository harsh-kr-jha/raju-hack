# Raju care agent architecture

For the proposed next version, see the [fitness companion plan](FITNESS_COMPANION_PLAN.md). It traces the current pilot's limits and specifies how private memory, tool use, and adaptive scheduling should work together. The pilot still uses the existing conversation and scheduling paths.

## Decision

Run one event-driven agent per care receiver. Keep the Flutter app, FastAPI server and Sarvam integration. Use a persisted job queue and a small Python decision pipeline. The language model interprets replies, proposes actions and writes short conversational messages. The server owns the care records, permissions, clocks and delivery. Each run has a small tool budget and ends after it records a decision.

Start with SQLite and one worker for the emulator and family pilot. Put job claiming behind a small interface so a deployment can move to Postgres and a dedicated worker when it needs multiple workers or higher availability. Consider Temporal when resuming complex workflows across outages or coordinating services becomes a major part of the system. LangGraph can help if Raju later needs branching conversations that pause and resume across several steps.

## Goals and personal context

| Goal | What Raju collects | What Raju can decide |
| --- | --- | --- |
| Prescribed medicine | The approved instructions and the parent's own report of whether they followed them | Remind at the approved time. Choose how to ask for a report and whether to use a permitted confirmation follow-up. |
| Ayurvedic products and supplements | The family-supplied instructions, their source, and the parent's report | Apply the same controls as medicine. Ask the caretaker to clarify incomplete or conflicting instructions. |
| Meals and nutrition | Meal, reported foods or drinks, time, optional portions, and corrections | Choose which missing detail matters for the goal and ask a short question. Record a meal already reported in chat and cancel redundant questions. |
| Physical wellbeing | How the parent feels, what they say changed, when it began if volunteered, and whether they want help | Choose a suitable time for a brief check-in and when to ask one neutral clarification. |
| Mood and wellbeing | The parent's own description and whether they would like someone to reach out | Choose a gentle check-in or suggest a conversation. Use the parent's sharing preferences for this category. |
| Unexpected change | The parent's words, time and any request to contact someone | Offer the approved contact path. Use an approved escalation rule if one exists. |

Keep these goal domains separate so a nutrition question cannot answer a medicine check-in. A single message can contain several observations. Link each to its source and preserve the difference between a self-report, a clarification, silence and an explicit refusal. Scores such as adherence or trend summaries must expose the observations they came from and how many check-ins are still unanswered.

Store a short per-parent profile with language, quiet hours, preferred check-in windows and accessibility preferences. Store goals, instructions, observations and consent as structured records with timestamps and revision IDs. On each run, retrieve the active goals, relevant recent observations, outstanding prompts and a short slice of related chat. Give Sarvam only the fields needed for that decision. Parent messages supply observations and preferences. They carry no authority to grant access or change the approved medication record.

## What wakes the agent

| Wake-up | Work to do |
| --- | --- |
| Parent sends text or audio | Transcribe audio if needed. Route the reply to the applicable goals or ask which question it answers. Save confirmed observations and cancel any now-redundant follow-ups. |
| A goal is created or revised | Read the goal and recent relevant context. Fill missing fields with caretaker questions and propose the next eligible action. |
| An adaptive goal's review job becomes due | Decide whether there is useful data to collect now, later in the approved window, or whether to skip today. |
| A fixed reminder becomes due | Deliver the approved reminder and record its occurrence. This job can run during an AI outage. |
| A permitted follow-up becomes due | Recheck the latest reply, permission and attempt budget. Ask for confirmation if the result is still outstanding. |
| A relevant observation or digest deadline arrives | Decide whether an authorized update is useful now, can wait for the daily digest, or adds nothing new. |

A model run creates a proposal such as “ask about lunch between 13:30 and 15:00” with a goal ID, time, expiry and reason code. Server policy converts a valid proposal into a queued job. Store the due time in UTC and keep the originating local time and time zone with the goal. A worker claims due jobs, rechecks their revision and permissions, and records what happened. Between triggers the model is idle. Polling the queue does not call the model.

A local calendar window, a follow-up delay and a latest delivery time are three different fields. After downtime, expire stale check-ins and let the planner propose another eligible opportunity. For a missed fixed reminder, record delivery status and apply the family's approved missed-reminder policy. Use a unique action key per goal revision, occurrence and action. Write chat messages and their notification outbox entries in the same transaction. Give jobs a lease and bounded retries so a restart does not duplicate a prompt. A parent reply, pause or consent change invalidates queued actions that are no longer appropriate.

## Tools the model can request

| Tool | Allowed result |
| --- | --- |
| `get_goal_context` | Read approved instructions, recent relevant observations and unresolved questions scoped to this parent. |
| `record_observation` | Propose a typed fact with its source message and event time. The server validates the schema and routes ambiguous reports for clarification. |
| `ask_parent` | Propose one short question linked to a goal, in the parent's preferred language. |
| `plan_check_in` | Suggest a time for an adaptive question within an approved window or skip it with a reason. |
| `plan_confirmation_follow_up` | Suggest a single follow-up within the limits of the approved routine. |
| `propose_goal_change` | Draft a change or a question for the caretaker. Approval is required before it affects delivery. |
| `request_family_update` | Select a reason and shared observation IDs. The server decides eligibility and destination from the family's rules. |
| `suggest_conversation` | Suggest a question for the parent or something the son could ask on their next call. The son's suggestion uses only shared observations. |

Give the model typed tools through Sarvam Chat Completions V2. Use Sarvam for understanding, short replies and bounded planning. Reuse Saaras for recordings and Bulbul for read-aloud. A handler validates any model request before saving data or enqueuing a job. Fixed messages, exact quick replies and routine clock operations can use templates and server logic.

## Guardrails and family updates

- A medicine or supplement goal requires an approved instruction and schedule. Preserve its source and revision. Raju can time its check-in about whether the action happened. Dose, frequency, administration time and any instruction after a missed dose require human confirmation from the appropriate care source. A follow-up asks whether the action already happened.
- Adaptive check-ins use an approved envelope covering topics, windows, quiet hours, daily question limit and follow-up allowance. Open questions and recent replies count against that allowance. A useful default for a family to review is one question per interaction and at most one follow-up per open check-in.
- Treat unusual physical or mental reports as the person's words. Ordinary nudges and the evening digest are separate from the path for someone asking for immediate help. A production escalation flow needs an approved policy, a verified destination and a clear parent-facing contact action. Do not wait for a scheduled digest when an approved immediate action applies.
- Every result keeps its source and a record of when it was confirmed or corrected. A caregiver summary uses the current consent for each category and checks it again at delivery. Push text stays generic. Drafted notifications cannot target a person chosen from chat text.
- The son can open a live goal dashboard at any time. Show the latest shared result, whether it is self-reported, unanswered or pending, and the next scheduled action where he has permission. For proactive messages, send a useful shared change once, or bundle routine outcomes into the agreed digest. A conversation suggestion should be a neutral question tied to something the parent agreed to share.
- Log the trigger, goal revision, approved action type, outcome, source event IDs and whether policy allowed it. Store operational reasons such as `meal_already_reported`, `outside_allowed_window` and `sharing_disabled`. Keep raw health text and recordings out of operational logs.

## Pilot implementation

Raju 0.3 stores typed goals, observations and scheduled jobs in SQLite alongside the existing routines. Existing routines keep their schedules and approvals. To apply the medicine or supplement controls to an existing routine, add a typed goal with its source and get the parent's approval. Pause the previous routine once the new one is active. An active meal goal takes over today's legacy lunch prompt.

The pilot uses IST and a single server with separate scheduling and model workers. It allows up to four adaptive questions across a parent's goals in one day, including follow-ups and clarifications. Fixed reminders retain their approved schedule. Status sharing is per goal. Raw reports stay private. Important wellbeing updates have a separate opt-in and a daily cap per parent. The contact path uses the Android dialer or an explicitly requested notification to the approved caretaker.

See [the Raju runbook](RAJU.md#try-the-care-goals-agent) to try the full flow with fictional data.

## References

- [Sarvam Chat Completions and tool calling](https://docs.sarvam.ai/api/token-factory/chat-completions)
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) and [approval interrupts](https://docs.langchain.com/oss/javascript/langgraph/interrupts)
- [Temporal durable timers](https://docs.temporal.io/develop/python/workflows/timers) and [schedules](https://docs.temporal.io/develop/typescript/workflows/schedules)
- [FDA guidance on medication timing and doses](https://www.fda.gov/consumers/womens-health/use-medicines-wisely) and [supplements alongside medicines](https://www.fda.gov/consumers/consumer-updates/mixing-medications-and-dietary-supplements-can-endanger-your-health)
