from django.db import models


class WaitlistSignup(models.Model):
    """One person who asked for early access on the public site.

    Deliberately not organisation-scoped, unlike nearly everything else in
    `services/`: the people in this table have no account and no tenant
    yet — that is the whole point of a waitlist — so there is nothing to
    hang them off and no visibility rule to apply. Nothing in the product
    reads this table; it is read in the Django admin and exported.

    `email` is unique and stored lowercased, so the same address signing up
    twice updates the row that exists rather than making a second one. That
    also makes the join endpoint idempotent, which matters because the site
    retries a failed submit and because people press Join twice.

    `token_hash` is how the thank-you page attaches that person's feedback
    without an email address in the URL (services/waitlist/tokens.py). It
    is kept for the row's whole life, not expired: the questions are worth
    answering whenever someone gets round to them, and the token grants
    nothing except the ability to add feedback rows to one signup.
    """

    class Meta:
        ordering = ["-created_at"]

    email = models.EmailField(unique=True)
    #: Optional on the form — one extra field costs signups, and a first
    #: name is only needed when a human writes back.
    name = models.CharField(max_length=120, blank=True)
    #: Where they came from: `utm_source` when the link carried one, else
    #: the referring host. Kept short on purpose; this is for "which post
    #: worked", not for building a profile of anyone.
    source = models.CharField(max_length=100, blank=True)
    #: The path on the site the form was submitted from, so a second
    #: landing page can be told apart from the first.
    landing_path = models.CharField(max_length=200, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.email


class WaitlistFeedback(models.Model):
    """What one person said after joining: the second step of the signup.

    Append-only by design — a second answer makes a second row instead of
    overwriting the first. Someone who comes back and changes their mind is
    the most interesting person in the table, and an `update` would throw
    exactly that away. Read newest-first; the older rows are the history.

    Every field is optional except the rule that at least one of them must
    be answered (WaitlistFeedbackSerializer), so the page can ask six
    questions and still accept someone who only answers one.
    """

    class Role(models.TextChoices):
        CUSTOMER_SUCCESS = "customer_success", "Customer success / account management"
        SALES = "sales", "Sales"
        SUPPORT = "support", "Support"
        OPERATIONS = "operations", "Operations"
        ENGINEERING = "engineering", "Engineering / product"
        FOUNDER = "founder", "Founder"
        LEADERSHIP = "leadership", "Manager or leadership"
        OTHER = "other", "Something else"

    class TeamSize(models.TextChoices):
        SOLO = "1", "Just me"
        SMALL = "2-10", "2–10"
        MEDIUM = "11-50", "11–50"
        LARGE = "51-200", "51–200"
        XLARGE = "200+", "More than 200"

    class FirstUse(models.TextChoices):
        TICKET_FROM_MESSAGE = "ticket_from_message", "Turn a message into a ticket"
        DRAFT_REPLY = "draft_reply", "Draft the reply I owe"
        MEETING_PREP = "meeting_prep", "Prepare tomorrow's meeting"
        ASK_ABOUT_ACCOUNT = "ask_about_account", "Ask about an account or a project"
        DAILY_SHORTLIST = "daily_shortlist", "The daily shortlist of what to do"
        OTHER = "other", "Something else"

    #: The known tool slugs the `tools` list may contain. A plain list
    #: rather than a model: these are the names on the page's checkboxes,
    #: they change whenever the page does, and a new one must never be a
    #: migration. Anything unknown is refused by the serializer so a typo
    #: in the page can't quietly poison the answers.
    TOOLS = [
        "slack",
        "teams",
        "jira",
        "linear",
        "asana",
        "monday",
        "notion",
        "gmail",
        "outlook",
        "salesforce",
        "hubspot",
        "zendesk",
        "intercom",
        "github",
        "other",
    ]

    class Meta:
        ordering = ["-created_at"]

    signup = models.ForeignKey(WaitlistSignup, related_name="feedback", on_delete=models.CASCADE)
    role = models.CharField(max_length=32, choices=Role.choices, blank=True)
    team_size = models.CharField(max_length=16, choices=TeamSize.choices, blank=True)
    #: Which tools their work actually lives in, as slugs from TOOLS. This
    #: is the answer that decides which connector is built next, which is
    #: why it is asked of everyone and not only of people who liked it.
    tools = models.JSONField(default=list, blank=True)
    first_use = models.CharField(max_length=32, choices=FirstUse.choices, blank=True)
    #: Free text, in the three shapes worth asking for: what landed, what
    #: didn't, and anything the questions missed.
    liked = models.TextField(blank=True)
    missing = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.signup.email} ({self.created_at:%Y-%m-%d})"


class WaitlistQuestion(models.Model):
    """A follow-up a visitor asked underneath one FAQ answer, and the reply
    they were given there and then.

    The reply is generated (services/waitlist/answering.py) and stored
    verbatim, which is the reason this table exists rather than just a
    counter. A sentence was published to a stranger in the company's voice;
    there has to be a record of exactly what it said, under which question,
    so it can be read back and the page or the corpus fixed. Treat the rows
    as copy that went out, not as analytics.

    Not organisation-scoped and not tied to a signup — asking is allowed
    before joining, and making people join first would cost us the
    question. `signup` is filled in only when the asker had already joined
    in the same browser session and the page had a token to send.
    """

    class Outcome(models.TextChoices):
        #: The model answered from the corpus and the guard passed it.
        ANSWERED = "answered", "Answered"
        #: The model said the corpus does not settle it. The honest case,
        #: and the most useful column in the table: a pile of these under
        #: one FAQ key is a question the page should answer itself.
        DEFERRED = "deferred", "Not covered — deferred to a human"
        #: The model wrote something and `answering._unsafe` refused it.
        #: Read these: each one is either a prompt worth hardening or a
        #: guard that is too blunt.
        GUARDED = "guarded", "Answer withheld by the guard"
        #: No model configured, or the call failed. Nothing to learn about
        #: the question from this, but the question is still here.
        UNAVAILABLE = "unavailable", "No answer available"
        #: The day's allowance of model calls was already spent
        #: (settings.WAITLIST_ASK_DAILY_CAP). Worth watching as a count: a
        #: handful on one day is the cap doing its job, a wall of them every
        #: day means the cap is set below what the page actually gets asked.
        CAPPED = "capped", "Daily cap reached — deferred to a human"
        #: `input_filter.classify` refused the question before any model saw
        #: it. Unlike every outcome above, nothing was generated here at all
        #: — read these with `category` to see what the page is being probed
        #: for. A run of `technical_ip` is someone taking the product apart;
        #: a run of `business_sensitive` under one FAQ key is usually the
        #: page failing to answer something it should answer itself.
        BLOCKED = "blocked", "Refused before the model — off limits"

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            # The two ways these are read: newest first for a morning's
            # questions, and grouped by which answer prompted them.
            models.Index(fields=["faq_key", "-created_at"], name="waitlist_q_faq_created"),
            models.Index(fields=["outcome", "-created_at"], name="waitlist_q_outcome_created"),
        ]

    #: Which FAQ answer this was asked under, as a key from
    #: `corpus.ANSWERABLE`. A plain CharField rather than choices: the keys
    #: belong to the page's copy and a new one must not be a migration.
    faq_key = models.CharField(max_length=60)
    question = models.TextField()
    #: What the visitor was actually shown — the model's answer, or the
    #: deferral sentence. Never blank.
    answer = models.TextField()
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    #: For a GUARDED outcome only: what the model wrote before the guard
    #: threw it away. Kept out of `answer` so that column stays "what was
    #: published" and this one stays "what nearly was".
    rejected_answer = models.TextField(blank=True)
    #: Which guard refused it, when one did: price, compliance, training,
    #: date, internals. The *output* side — set when a model wrote something
    #: and `answering._unsafe` threw it away.
    guard = models.CharField(max_length=32, blank=True)
    #: For a BLOCKED outcome only: which `input_filter` category refused the
    #: question — technical_ip, business_sensitive, prompt_injection. Kept
    #: apart from `guard` on purpose: that column means "a model wrote
    #: something we would not publish", this one means "we never asked".
    #: Collapsing them would lose exactly the distinction worth reading.
    category = models.CharField(max_length=32, blank=True)
    signup = models.ForeignKey(
        WaitlistSignup,
        related_name="questions",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.faq_key}: {self.question[:60]}"
