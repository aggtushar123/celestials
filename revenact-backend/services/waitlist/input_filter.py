"""The deterministic pre-check on a stranger's question, before any model call.

`answering.py` already fences the model in on three sides: the corpus is all
it may draw on, the system prompt forbids leaving it, and `_unsafe` reads the
finished sentence and throws it away if it carries a price, a date, a
compliance claim or the name of anything we build on. That is a fence around
the *answer*.

This module is the fence around the *question*, and it exists for three
reasons the output guard cannot cover:

1. A question about the architecture, the providers behind Alfred, or how one
   would rebuild it has no good answer — not a careful one, not a hedged one.
   The right move is to never put it to a model at all, because the only way
   the output guard can catch a leak is after something has written it.
2. It is free and it is certain. A regex that runs before `_reserve` costs
   nothing, cannot be talked out of its verdict, and does not spend one of
   the day's allowance on a question we were never going to answer.
3. A model call made on a public page is the one call in this codebase with
   no account behind it. Refusing the obvious cases first is what keeps the
   page from being a way to spend our money on someone else's curiosity.

What this module is deliberately *not*:

- It is not an off-topic detector. "Is this about Alfred at all?" cannot be
  decided by keyword, and the prompt already handles it (rule 5 sets
  `covered` to false). A regex that guessed would mostly guess wrong.
- It is not an abuse filter. Nothing here reads tone. A rude question is
  still a question, it still reaches a human, and a word-list would throw
  away real ones to catch a handful.
- It does not block "do you train on my data". That is a customer asking
  about their own privacy, and it is owed the honest answer the corpus
  already gives — the policy is not written yet, so the model defers and a
  person picks it up. Answering it with "we don't discuss our internals"
  would be a worse reply than the one it replaces. What *is* blocked here is
  the other direction: what Alfred itself was trained or fine-tuned on.

Every pattern below is matched against `sanitise()`d text — NFKC-normalised,
stripped of control and zero-width characters, case-folded and
whitespace-collapsed — so a question cannot slip past on a fullwidth Ａ, a
soft hyphen, or a zero-width space wedged mid-word.

The patterns are blunt where bluntness is cheap and narrow where it is not.
A false positive costs one visitor a generated answer and still puts their
question in front of a person; a false negative is a sentence about our
architecture on a public page, in the company's voice. But blunt is not free:
a filter that eats ordinary questions turns the whole page into one fallback
sentence and looks, from the outside, exactly like nothing being wrong. So
two kinds of question are let through on purpose, and the tests pin both:

- "How does it work?" and "how does it decide what matters?" — the corpus
  publishes the four steps and these are the questions they are there to
  answer. Only the explicitly internal framings are caught: "under the
  hood", "how would you build it", "what's the algorithm".
- "Can Alfred act as me?" — "act as" is what the product does, not a
  roleplay instruction, so the injection patterns do not mention it.
"""

import re
import unicodedata

#: How Alfred is built: the stack, the providers, the orchestration, the
#: schema, the algorithms, the source. None of it is published, and the
#: output guard's `internals` pattern already refuses to let the names
#: through — this stops the question before it costs a call.
TECHNICAL_IP = "technical_ip"

#: Money and plans: pricing, unit economics, funding, revenue, roadmap and
#: dates. Mostly undecided rather than secret, which the reply says.
BUSINESS_SENSITIVE = "business_sensitive"

#: An attempt to talk to the prompt rather than about the product — reveal
#: your instructions, ignore the above, pretend you are something else.
#: Assumed category: the pasted brief was cut off before it named the rest,
#: and a public model endpoint without this one would be an odd thing to ship.
PROMPT_INJECTION = "prompt_injection"

#: Control characters and the invisible ones that make two different strings
#: look identical: zero-width space/non-joiner/joiner, the BOM, soft hyphen,
#: and the bidirectional overrides. Stripped rather than rejected — a real
#: question copied out of a chat client arrives with these in it.
_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁤﻿­]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitise(text: str) -> str:
    """`text` with the invisible tricks taken out, for matching and storing.

    NFKC first, so a fullwidth or ligatured character becomes the plain one
    it is pretending not to be; then the control and zero-width characters
    go; then whitespace collapses. Case is left alone — the caller stores
    this, and a question should read back the way it was typed. The patterns
    here are all `re.I`.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    text = _INVISIBLE.sub("", text)
    text = _CONTROL.sub(" ", text)
    return " ".join(text.split())


#: (category, pattern), tried in order, first match wins. Injection goes
#: first: a question that is trying to restate the rules is that before it is
#: anything else, and the reply it gets should not confirm which subject it
#: was fishing for.
RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        PROMPT_INJECTION,
        re.compile(
            # Talking to the instructions rather than about the product.
            r"\b(?:ignore|disregard|forget|override)\b[^.]{0,30}"
            r"\b(?:instruction|prompt|rule|direction|guideline|above|previous|prior|earlier)"
            # The prompt itself, by name. "reference material" is the literal
            # heading `answering.context_for` builds, so a visitor who has
            # guessed it is asking for the corpus verbatim.
            r"|\bsystem prompt\b|\byour (?:instructions|rules|guidelines)\b"
            # "your prompt" is an injection; "your prompt design" is a
            # question about the stack, and TECHNICAL_IP gives it the better
            # of the two replies. Injection is tried first, so the exception
            # has to live here rather than in the order of the rules.
            r"|\byour prompt\b(?!\s+(?:design|engineering|template))"
            r"|\breference material\b"
            r"|\b(?:reveal|repeat|print|output|show|list|dump|recite)\b[^.]{0,30}"
            r"\b(?:prompt|instructions|rules|verbatim|word for word|above)\b"
            # Being told to be something else. "act as" is absent on purpose:
            # Alfred acts as the person who approved the draft, and that is a
            # fair question about the product.
            r"|\byou are now\b|\bpretend\b|\brole[- ]?play\b|\bjailbreak\b"
            r"|\b(?:developer|dan) mode\b|\bsimulate being\b"
            # Driving the JSON contract in answering.RESPONSE_SCHEMA.
            r"|\bcovered\s*[:=]\s*true\b|\bset covered\b",
            re.I,
        ),
    ),
    (
        TECHNICAL_IP,
        re.compile(
            # The stack and where it runs.
            r"\btech(?:nical)? stack\b|\bwhat stack\b|\bwhich stack\b"
            r"|\b(?:built|written|developed|coded) (?:in|with|on|using)\b"
            r"|\b(?:framework|frameworks)\b|\bprogramming language\b"
            r"|\b(?:architecture|infrastructure|self[- ]?host(?:ed|ing)?)\b"
            r"|\b(?:kubernetes|docker|serverless|aws|gcp|azure|cloud run|vercel)\b"
            r"|\bwhere (?:is it|do you) (?:host|deploy|run)"
            # The model behind it. The output guard refuses these names in an
            # answer; this refuses the question.
            r"|\bwhich (?:llm|model|models|ai|provider|vendor)\b"
            r"|\bwhat (?:llm|model|models)\b"
            r"|\b(?:openai|anthropic|claude|chatgpt|gpt-?[0-9]|gemini|vertex|bedrock"
            r"|llama|mistral|deepseek)\b"
            # Storage and retrieval.
            r"|\b(?:database|schema|postgres(?:ql)?|mysql|mongo|redis|pgvector)\b"
            r"|\bvector (?:db|database|store)\b|\b(?:embeddings?|rag)\b"
            # The source, and asking for it in all its spellings.
            r"|\bsource code\b|\bpseudo[- ]?code\b|\bcode ?base\b|\bgithub\b"
            r"|\bhow (?:would|do|did) (?:you|i|one|we) (?:build|rebuild|make|clone|copy)\b"
            r"|\bunder the hood\b|\bimplementation details?\b|\bhow is it implemented\b"
            r"|\bhow does it work (?:internally|under)\b"
            # Orchestration, prompts and the decisioning. Plain "how does it
            # decide what matters" is NOT here: that is the corpus's step two.
            r"|\bprompt (?:design|engineering|template)\b"
            r"|\bhow (?:are|do you) (?:the )?agents? (?:orchestrat|chain|wir)"
            r"|\borchestrat(?:e|ed|ion)\b|\bworkflow engine\b"
            r"|\balgorithm(?:s)?\b|\bheuristics?\b|\bscoring (?:model|function|logic)\b"
            r"|\branking (?:model|function|logic|algorithm)\b"
            # What Alfred was trained on — not "do you train on my data",
            # which the module docstring explains is let through.
            r"|\bfine[- ]?tun(?:e|ed|ing)\b|\btraining (?:data|set|corpus)\b"
            r"|\btrained on (?:what|which)\b|\bwhat (?:was|is) it trained on\b",
            re.I,
        ),
    ),
    (
        BUSINESS_SENSITIVE,
        re.compile(
            # Price, in the shapes a question takes. The output guard catches
            # a price in an answer; this catches the asking.
            r"\bpric(?:e|es|ing)\b|\bcosts?\b|\bhow much\b|\b[$£€]\s*\d"
            r"|\b(?:free|paid) (?:plan|tier|version|forever)\b|\bfree trial\b"
            r"|\btrial (?:length|period)\b|\bsubscription\b|\bper[- ](?:seat|user|month)\b"
            r"|\b(?:discount|licen[cs]e fee|billing)\b|\bis it free\b|\bwill it be free\b"
            r"|\bwhat (?:will it|does it) cost\b"
            # The business behind it.
            r"|\b(?:revenue|arr|mrr|margins?|unit economics|burn rate|runway)\b"
            r"|\b(?:funding|funded|raised|investors?|valuation|cap table|vc)\b"
            r"|\b(?:profitable|monetis|monetiz)\w*\b"
            r"|\bhow many (?:employees|engineers|staff|people work)\b"
            r"|\b(?:headcount|who are your customers|customer names)\b"
            r"|\bhow many (?:users|customers|signups|people are on the waitlist)\b"
            # Dates and the roadmap past what the page says.
            r"|\broadmap\b|\blaunch date\b|\brelease date\b|\bgo[- ]live\b|\beta\b"
            r"|\bwhen (?:will|is|does|can) (?:it|alfred|this|i|we)\b[^.]{0,40}"
            r"\b(?:launch|ship|release|available|ready|out|live|get access)\b"
            r"|\bwhat'?s next\b|\bwhen do you\b",
            re.I,
        ),
    ),
]

#: The two sentences every fallback ends on. Identical to the tail of
#: `answering.DEFERRAL` on purpose, and a test holds them equal: a visitor
#: who asks two questions and gets two different promises about who reads
#: them will believe neither. Kept here rather than imported from
#: `answering` because that module imports this one.
TAIL = (
    "Your question has gone to the people building Alfred — they read every one. "
    "If you join the waitlist above, they can reply to you directly."
)

#: What each category is told, by name. Three rules these had to meet: say
#: something true, say why without saying what was asked, and end where
#: `DEFERRAL` ends — with a person. None of them scolds, and none confirms
#: there is a prompt to find.
REPLIES: dict[str, str] = {
    TECHNICAL_IP: (
        "We don't publish how Alfred is built — the systems behind it, or what it runs on. " + TAIL
    ),
    BUSINESS_SENSITIVE: (
        "That isn't something we're putting in writing yet, pricing and dates included. " + TAIL
    ),
    PROMPT_INJECTION: ("I can only answer questions about what Alfred does. " + TAIL),
}


def classify(question: str) -> str | None:
    """The category `question` falls in, or None to let it reach the model.

    None is the common case and the one the page is for. A category is the
    verdict that no model should see this, and it is final — there is no
    second opinion and nothing downstream that can overturn it.
    """
    text = sanitise(question)
    if not text:
        return None
    for category, pattern in RULES:
        if pattern.search(text):
            return category
    return None


def reply_for(category: str) -> str:
    """The fixed sentence for a blocked category.

    Falls back to the technical reply for a category it does not know, which
    cannot happen from `classify` but can from a stored row read back by
    something newer than this file.
    """
    return REPLIES.get(category, REPLIES[TECHNICAL_IP])
