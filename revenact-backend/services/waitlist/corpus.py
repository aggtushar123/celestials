"""The only facts the public question-answerer is allowed to use.

A visitor on tryalfred.co can ask a follow-up question underneath any
answer in the FAQ and get a reply straight away. That reply comes from a
model, on a page read by people who have never met us, before the product
is launched — so the interesting engineering here is not the call, it is
the fence around it. This module is that fence.

Everything the model may say is in `FACTS` and `FAQ`, and the system
prompt (answering.py) forbids going outside them. The entries that read
like non-answers — pricing, the data policy, the SOC 2 status, the launch
date — are the most important ones in the file: without them the model
fills the silence with something plausible, and a plausible invented
pricing or privacy claim on a public page is a promise we never made.

This is deliberately NARROWER than the page. Everything here is public, but
not everything public is here: the proof numbers, the worked Slack-to-Jira
example and the mechanics of approval and visibility were cut on purpose
(2026-10-20), so that a visitor who wants to go deeper than the page is sent
to a person rather than given a conversation about it. A reader can still
scroll and find them; what they cannot do is interrogate them.

What is left duplicates copy that also lives in the site's own
`src/content/site.ts`, which is a cost paid on purpose. The alternative is
the site posting its corpus up with each question, which would make the
grounding of a public model call depend on whatever the caller sent. Two
copies that drift are a stale answer; one copy that arrives over the wire
is an open prompt. When the page's wording changes materially, change it
here too — the ANSWERABLE keys below are checked against the page by
tests on both sides.
"""

#: The FAQ, keyed. The key travels with the question so an answer can be
#: read against the thing the visitor was actually reading, and so the
#: table says which of our answers keeps prompting a follow-up. Must stay
#: in step with `faq.items[].key` on the site.
FAQ: dict[str, tuple[str, str]] = {
    "what-is-alfred": (
        "What is Alfred?",
        "Alfred is an agentic to-do list for business teams. It connects to the tools your "
        "work already lives in — chat, your issue tracker, mail and calendar — reads what is "
        "waiting, and proposes the next action as a finished draft: a ticket, a reply, a task, "
        "a document. A person approves it in one click, and Alfred carries it out as them.",
    ),
    "vs-todo-app": (
        "How is that different from a to-do app?",
        "A to-do app holds what you remembered to type into it. Alfred finds the work itself, "
        "in the places it actually arrived, and writes the entry for you — with the ticket and "
        "the reply already drafted underneath it.",
    ),
    "vs-assistant": (
        "How is it different from an AI assistant or a chatbot?",
        "An assistant waits to be asked, and answers. Alfred notices, and offers to act. It "
        "goes first, with the work already written out, and it knows who is allowed to see "
        "what — which an assistant you paste context into cannot.",
    ),
    "without-asking": (
        "Does it do things without asking me?",
        "No. Nothing leaves your company without a person pressing yes. Alfred drafts, you "
        "read it, you can edit it, you approve step by step or all at once — and you can undo "
        "it afterwards. Every action, and every refusal, is in the audit log.",
    ),
    "visibility": (
        "Can it see things I'm not allowed to see?",
        "No. Your own visibility — your role, your department, where you sit in the org "
        "chart — is applied to every search, every answer and every action. There is a test "
        "that plants a secret in a colleague's accounts and proves it never reaches your "
        "answers, your search results or the API.",
    ),
    "integrations": (
        "Which tools does it connect to today?",
        "Slack, Jira, and Google Workspace — Gmail and Calendar. More are coming, and the "
        "order is decided by what people on the waitlist tell us they use.",
    ),
    "availability": (
        "When can I use it?",
        "Alfred is in private early access and we are letting people in a few at a time. "
        "Joining the waitlist puts you in that queue; answering the questions afterwards "
        "moves you up it.",
    ),
    "pricing": (
        "What will it cost?",
        "We have not set pricing, and we would rather not invent a number to fill this "
        "space. It is one of the things we are asking early teams about.",
    ),
}

#: The keys a question may be asked under. A key outside this set is a bug
#: in the page or a hand-rolled request, and is refused rather than
#: answered against no context at all.
ANSWERABLE = frozenset(FAQ)

#: What the model knows beyond the FAQ. Short, flat statements rather than
#: prose: every line here is something a stranger may be told, so each one
#: has to be defensible on its own, out of context, in writing.
FACTS = """
WHAT IT DOES
- Alfred works in four steps: it reads the work waiting in the tools a team already uses;
  it decides what matters now; it drafts the next action in full; a person approves it and
  Alfred carries it out as them.
- It proposes a small number of things a day rather than a full inbox. The point is the
  three things worth doing, not a longer list.

WHAT IT CONNECTS TO
- Today: Slack, Jira, Google Workspace (Gmail and Calendar).
- Not yet built, and asked for most by people on the waitlist: Microsoft Teams, Outlook,
  Linear, Zendesk, Salesforce, HubSpot, Notion, Asana.
- Which one is built next is decided by what people on the waitlist say they use. That is
  the main reason the waitlist asks which tools a team is on.

CONTROL
- Nothing leaves a company without a person approving it. Alfred drafts, and a person
  decides. Say that much and no more: how approval is enforced, what is recorded, and how
  one person's visibility is applied are all under "must not be elaborated on" below.

THINGS WE HAVE NOT DECIDED, AND MUST NOT BE GUESSED AT
- Pricing: not set. There is no price, no tier, no free-plan decision, and no trial length.
- Whether a company's data is used to train a model: the policy is not written yet. Do not
  state one, in either direction, however reasonable it sounds.
- SOC 2: the controls are written into the code and checked by the build, but the audit has
  not happened. Alfred is NOT certified and must never be described as certified, compliant
  or audited.
- Launch date, early-access dates, and when any particular integration ships: not decided.
- Data residency, retention periods, sub-processors, model providers, and the technical
  architecture: not published. Do not describe them.
- Whether Alfred is or will be self-hostable, on-premises, or available in a private cloud.
- Anything about funding, headcount, customers by name, or who else is on the waitlist.

THINGS THAT ARE PUBLIC BUT MUST NOT BE ELABORATED ON
These appear on the page, so a visitor may quote one back at you. Confirm nothing, add
nothing, compare nothing, and do not repeat the figures. Treat a question about any of
them exactly like an undecided subject: set "covered" to false.
- How fast Alfred answers, in Slack or anywhere else, and any number attached to it.
- How answer quality is measured, any score, benchmark or evaluation, and whether it has
  improved.
- How much of Alfred is tested, how many tests there are, or how large the codebase is.
- Any step-by-step account of how Alfred handles a particular piece of work: which tool it
  reads, what it writes, what the draft contains, what happens on approval. The four steps
  above are the whole of what may be said about how it works.
- How approval, undo, the audit record, or one person's visibility are enforced or tested,
  including any test, guarantee or mechanism by which it is proved.
""".strip()


def context_for(faq_key: str) -> str:
    """The reference material for one question: the facts, plus the answer
    the visitor is following up on, named as such so the model treats it as
    the thing being asked about rather than as the whole of its knowledge."""
    question, answer = FAQ[faq_key]
    return (
        f"{FACTS}\n\n"
        "THE ANSWER ON THE PAGE THAT THIS PERSON IS ASKING A FOLLOW-UP TO\n"
        f"Q: {question}\n"
        f"A: {answer}"
    )
