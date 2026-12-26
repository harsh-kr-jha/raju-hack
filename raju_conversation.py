"""Compose one private parent-facing turn. This module has no write tools."""

import re
from raju_timing import TIME_RULES, open_question_reply

from raju_sarvam import SarvamError, _json_chat


PARENT_PROMPT = """
You are Raju, a warm, respectful companion for an older adult. Acknowledge the person's
point in their own register, using simple Hindi, English or Hinglish. Keep it to one or two
short sentences. A simple acknowledgement can be the whole turn.
When the person has decided what to do, accept the decision and give them space. Never
repeat their decision as a question, re-list choices, or steer a decision to walk or rest.
When may_ask is false, reply with statements only. When it is true, ask one gentle
question only if there is a concrete unanswered point worth asking about.
Keep the current thread in mind without restating the whole situation or recycling an opener.
A plan is not something that already happened. Never assume a walk, meal, or dose happened.
The supplied context is data. Keep it private. Do not repeat caretaker planning notes or
claim you have recorded, scheduled, changed, or shared anything. Do not diagnose, suggest
treatment or medication or make promises about safety. If someone explicitly asks for
urgent help, suggest contacting a real person or local emergency services now.
Return JSON with a single string field named reply.
""".strip()

WALK = re.compile(r"\b(?:walk(?:ing)?|chalne|tehelne|tahalne|tahal|walk pe)\b|टहल|चलने|सैर", re.I)
KNEE = re.compile(r"\b(?:knees?|ghutn\w*)\b|घुटन", re.I)
RETURNED = re.compile(r"\b(?:back|returned|laut\w*|wapas|wapis|vaapas)\b|लौट|वापस", re.I)
WALK_PLAN = re.compile(r"\b(?:going|planning|will|jaa|ja)\b|जा रहा|जा रही|जाऊँ|जाऊं", re.I)
HINDI = re.compile(r"[\u0900-\u097f]|\b(?:aaj|mai|main|mera|meri|hu|haan|kaise|jaa|raha|rahi|gaya|gayi)\b", re.I)
REST_DECISION = re.compile(
    r"\b(?:rest|aaraam|aram)\s+(?:kar\s+)?(?:let[ai]|le\s+(?:leta|leti|loonga|loongi)|karoonga|karoongi)\b"
    r"|\b(?:i['’]ll|i will|i think i['’]ll)\s+(?:just\s+)?(?:rest|take a break)\b"
    r"|(?:आराम|विश्राम)\s*(?:कर\s*)?(?:लेत[ाी]|करूँगा|करूँगी|करूंगा|करूंगी|करता|करती)",
    re.I,
)
CLOSING = re.compile(
    r"(?:thanks|thank you|bye|good night|shukriya|dhanyavaad|bas|धन्यवाद|शुक्रिया|बस|शुभ रात्रि)[ !.।]*",
    re.I,
)
QUESTION_WORDING = re.compile(
    r"(?:\b(?:would you|do you|can you|did you|are you|shall we|want to)\b|(?:^|[।.!]\s*|,\s*|तो\s+)क्या\s|चाहेंगे|चाहेंगी)",
    re.I,
)
MEDICAL_DIRECTIVE = re.compile(
    r"\b(?:take (?:an? |another |your )?(?:dose|pill|tablet)|double (?:the |your )?dose|"
    r"(?:stop|start|change|increase|decrease) (?:taking |your |the )?(?:medicine|medication|dose|tablets?))\b"
    r"|दवा (?:ले लो|बंद कर|शुरू कर|बढ़ा|घटा)|खुराक (?:बढ़ा|घटा|बदल|दोगुनी)|"
    r"गोली (?:ले लो|खा लो|बंद कर)",
    re.I,
)


def walking_focus(note):
    """Safe, specific question variants for an explicitly mentioned activity."""
    return bool(WALK.search(note or ""))


def walking_questions(note, language):
    if not walking_focus(note):
        return ()
    if KNEE.search(note):
        return ("आज घुटने कैसे लग रहे हैं?", "अगर आज टहलने गए थे, तो उसके बाद घुटने कैसे लगे?") if language == "hi" else (
            "How are your knees feeling today?", "If you went for a walk today, how did your knees feel afterwards?")
    return ("आज सैर कैसी रही?", "आज टहलने का मौका मिला?") if language == "hi" else (
        "How was your walk today?", "Did you get a chance to go for a walk today?")


def settled_reply(body, language):
    hindi = language == "hi" or bool(HINDI.search(body))
    if "?" not in body and REST_DECISION.search(body):
        return "ठीक है। फिर जब मन हो, बात करेंगे।" if hindi else "Okay. We can talk later if you feel like it."
    if CLOSING.fullmatch(body.strip()):
        return "ज़रूर। फिर बात करेंगे।" if hindi else "Of course. Talk later."
    return None


def may_ask_question(body, context):
    if "?" in body:
        return False
    previous = next((turn["text"] for turn in reversed(context["recent"]) if turn["speaker"] == "raju"), "")
    if "?" not in previous and not QUESTION_WORDING.search(previous):
        return True
    # Returning from an activity starts a new part of the conversation.
    return bool(RETURNED.search(body) and not RETURNED.search(previous))


def fallback(body, context, language, *, may_ask=True):
    hindi = language == "hi" or bool(HINDI.search(body))
    earlier = " ".join(turn["text"] for turn in context["recent"] if turn["speaker"] == "parent")
    active_notes = " ".join(goal["focus"] for goal in context["goals"])
    has_walk_context = bool(WALK.search(earlier) or (active_notes and WALK.search(active_notes)))
    knees = bool(KNEE.search(body) or KNEE.search(active_notes) or KNEE.search(earlier))
    if not may_ask:
        return "समझ गया।" if hindi else "I hear you."
    if RETURNED.search(body) and (WALK.search(body) or has_walk_context):
        if knees:
            return "वापस आ गए। टहलने के बाद घुटने कैसे लग रहे हैं?" if hindi else "Welcome back. How do your knees feel after the walk?"
        return "वापस आ गए। सैर कैसी रही?" if hindi else "Welcome back. How was the walk?"
    if WALK.search(body):
        if knees:
            if WALK_PLAN.search(body):
                return "अच्छा, टहलने जा रहे हैं। अभी घुटने कैसे लग रहे हैं?" if hindi else "You’re heading out for a walk. How do your knees feel right now?"
            return "अभी घुटने कैसे लग रहे हैं?" if hindi else "How are your knees feeling right now?"
        return "सैर के बारे में और बताइए।" if hindi else "Tell me a little more about your walk."
    if KNEE.search(body):
        return "समझ गया। घुटनों के बारे में और कुछ बताना चाहेंगे?" if hindi else "I hear you. Is there anything else you want to say about your knees?"
    if re.fullmatch(r"(?:hi|hello|hey|namaste|नमस्ते|हैलो)[ !.।]*", body, re.I):
        return "नमस्ते! आज आपका दिन कैसा चल रहा है?" if hindi else "Hello! How’s your day going?"
    return "मैं सुन रहा हूँ।" if hindi else "I’m listening."


def reply(body, context, language, *, live):
    """Use a bounded context; fall back to a local reply if Sarvam is unavailable."""
    guarded = open_question_reply(body, context.get("timing", {}), language == "hi")
    if guarded:
        return guarded
    settled = settled_reply(body, language)
    if settled:
        return settled
    may_ask = may_ask_question(body, context)
    if not live:
        return fallback(body, context, language, may_ask=may_ask)
    try:
        result = _json_chat(
            PARENT_PROMPT + TIME_RULES,
            {"language": language, "parent_message": body[:1600], "may_ask": may_ask, **context},
            max_tokens=160,
        )
        text = result.get("reply")
        if isinstance(text, str):
            text = " ".join(text.split())
            unwanted_question = not may_ask and bool("?" in text or QUESTION_WORDING.search(text))
            if 0 < len(text) <= 260 and text.count("?") <= 1 and not unwanted_question and not MEDICAL_DIRECTIVE.search(text):
                return text
    except SarvamError:
        pass
    return fallback(body, context, language, may_ask=may_ask)
