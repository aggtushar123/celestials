"""Meeting prep at once (`meeting_prep`): a meeting saved with a prep's
phrase in its title is checked as soon as its save commits, so its bundle
and priority notice reach Work in the same request as the sync, booking or
seed that saved it. The per-minute tick still catches anything missed."""

import logging

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from services.calendar.models import Meeting

from . import meeting_prep

logger = logging.getLogger(__name__)


def _check(meeting_id):
    try:
        meeting_prep.check_meetings(ids=[meeting_id])
    except Exception as exc:  # noqa: BLE001 - the tick tries again; the save stands
        logger.warning("meeting prep: the check failed: %s", type(exc).__name__)


@receiver(post_save, sender=Meeting, dispatch_uid="agents.meeting_prep")
def meeting_saved(sender, instance, raw=False, **kwargs):
    if raw or instance.all_day or meeting_prep.prep_for(instance.title) is None:
        return
    pk = instance.pk
    transaction.on_commit(lambda: _check(pk))
