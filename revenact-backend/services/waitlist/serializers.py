from rest_framework import serializers

from .models import WaitlistFeedback


class JoinSerializer(serializers.Serializer):
    """The first step: an address, and nothing that costs a signup.

    `email` is lowercased and trimmed here so the model's uniqueness means
    what people expect it to — Tushar@x.io and tushar@x.io are one person.
    """

    email = serializers.EmailField(max_length=254)
    name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    source = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    landing_path = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )

    def validate_email(self, value):
        return value.strip().lower()


class WaitlistFeedbackSerializer(serializers.ModelSerializer):
    """The second step. Every field optional, but a wholly empty answer is
    refused — an empty row is noise in the table and tells nobody
    anything, and without this check a double-submitted page would add
    one."""

    tools = serializers.ListField(
        child=serializers.ChoiceField(choices=WaitlistFeedback.TOOLS),
        required=False,
        allow_empty=True,
        max_length=len(WaitlistFeedback.TOOLS),
        default=list,
    )

    class Meta:
        model = WaitlistFeedback
        fields = ["role", "team_size", "tools", "first_use", "liked", "missing", "notes"]
        extra_kwargs = {
            "role": {"required": False, "allow_blank": True},
            "team_size": {"required": False, "allow_blank": True},
            "first_use": {"required": False, "allow_blank": True},
            "liked": {"required": False, "allow_blank": True, "max_length": 4000},
            "missing": {"required": False, "allow_blank": True, "max_length": 4000},
            "notes": {"required": False, "allow_blank": True, "max_length": 4000},
        }

    def validate_tools(self, value):
        # The page sends a checkbox set; order is meaningless and a
        # repeated slug is a bug in the page, not an answer.
        return sorted(set(value))

    def validate(self, attrs):
        if not any(attrs.get(field) for field in self.Meta.fields):
            raise serializers.ValidationError("Answer at least one question.")
        return attrs


class AskSerializer(serializers.Serializer):
    """A follow-up question asked under one FAQ answer.

    `faq_key` is checked against the corpus rather than taken on trust: a
    key we have no material for would otherwise be answered against the
    bare facts with no sense of what the person was reading, which is
    exactly the condition in which a model invents context.

    `question` is capped at 400 characters. That is enough for a real
    question and short enough that the field cannot be used as a way to
    push a long instruction into a model call on someone else's bill.
    """

    faq_key = serializers.CharField(max_length=60)
    question = serializers.CharField(max_length=400)
    #: Optional. Present only when the asker joined in the same session, so
    #: the question can be read next to the rest of what they told us.
    #: Uncapped here and discarded in `validate_token` instead of refused:
    #: a visitor whose stored token is stale or corrupt must still be able
    #: to ask a question, and a 400 would tell them to go away over a
    #: field they never filled in.
    token = serializers.CharField(required=False, allow_blank=True, default="")

    def to_internal_value(self, data):
        # DRF's CharField accepts an int or a float and stringifies it, so
        # `{"question": 12345}` would arrive as a five-character question and
        # be put to a model. The site's own route already refuses anything
        # that is not a string, and this is the same check on the other side
        # of it: the only caller is one server we run, but the layer that
        # costs money should not be relying on that.
        if isinstance(data, dict):
            for field in ("question", "faq_key"):
                if field in data and not isinstance(data[field], str):
                    raise serializers.ValidationError({field: ["Must be text."]})
        return super().to_internal_value(data)

    def validate_faq_key(self, value):
        from .corpus import ANSWERABLE

        if value not in ANSWERABLE:
            raise serializers.ValidationError("Unknown question.")
        return value

    def validate_token(self, value):
        from .tokens import MAX_TOKEN_LENGTH

        return value if len(value) <= MAX_TOKEN_LENGTH else ""

    def validate_question(self, value):
        # `input_filter.sanitise` rather than a bare `split()`: it also
        # normalises (NFKC) and drops the control and zero-width characters,
        # which matters twice over. The stored row is what a person reads
        # back, and it should not carry invisible padding; and the length
        # check below has to measure what is actually there, or four hundred
        # zero-width spaces would arrive as a question.
        from .input_filter import sanitise

        text = sanitise(value)
        if len(text) < 5:
            raise serializers.ValidationError(
                "That's a little short — what would you like to know?"
            )
        return text
