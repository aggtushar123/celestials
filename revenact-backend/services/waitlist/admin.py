from django.contrib import admin

from .models import WaitlistFeedback, WaitlistQuestion, WaitlistSignup


class FeedbackInline(admin.TabularInline):
    """Read-only: the answers are what someone said, and an admin editing
    them turns the table from evidence into opinion."""

    model = WaitlistFeedback
    extra = 0
    can_delete = False
    fields = ("created_at", "role", "team_size", "tools", "first_use", "liked", "missing", "notes")
    readonly_fields = fields


@admin.register(WaitlistSignup)
class WaitlistSignupAdmin(admin.ModelAdmin):
    list_display = ("email", "name", "source", "answered", "created_at")
    list_filter = ("source", "created_at")
    search_fields = ("email", "name")
    readonly_fields = ("token_hash", "created_at", "updated_at")
    inlines = [FeedbackInline]

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("feedback")

    @admin.display(boolean=True, description="Answered")
    def answered(self, signup):
        return bool(signup.feedback.all())


@admin.register(WaitlistFeedback)
class WaitlistFeedbackAdmin(admin.ModelAdmin):
    """Its own page as well as the inline, because the useful read is
    "every answer to 'what's missing', newest first", across signups."""

    list_display = ("signup", "role", "team_size", "first_use", "created_at")
    list_filter = ("role", "team_size", "first_use")
    search_fields = ("liked", "missing", "notes", "signup__email")
    readonly_fields = ("signup", "created_at")


@admin.register(WaitlistQuestion)
class WaitlistQuestionAdmin(admin.ModelAdmin):
    """Wholly read-only, because every row is copy that was already shown
    to someone. Editing one would not change what they read; it would only
    lose the record of it.

    The read worth having is `outcome`, then `faq_key`: a column of
    "deferred" under one FAQ key is that answer on the page failing, in a
    stranger's own words, and it is the cheapest product research on the
    site. A column of "guarded" is ours to fix, not theirs.
    """

    list_display = ("short_question", "faq_key", "outcome", "guard", "joined", "created_at")
    list_filter = ("outcome", "faq_key", "guard", "created_at")
    search_fields = ("question", "answer", "rejected_answer")
    readonly_fields = (
        "faq_key",
        "question",
        "answer",
        "outcome",
        "guard",
        "rejected_answer",
        "signup",
        "created_at",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("signup")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description="Question")
    def short_question(self, question):
        text = question.question
        return text if len(text) <= 80 else text[:79] + "\u2026"

    @admin.display(boolean=True, description="On the list")
    def joined(self, question):
        return question.signup_id is not None
