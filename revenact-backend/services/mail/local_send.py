"""Sending a draft that lives in Alfred only: the guided agent's email from an
Outlook mailbox ("Write an email", then "Send it"). Gmail drafts go through
`draft_send` (Gmail holds the draft); an Outlook draft has no provider copy,
so it is sent as a new message through the provider's send.

The order mirrors `draft_send`: the claim (open -> sending) is committed
before Microsoft is called, so a draft never goes twice. A refusal reopens
it; no answer leaves it sending, for its owner to check (Retry looks in Sent
mail first, by the step's key in a header). After a 2xx the sent copy is
filed on the draft's record, the draft is marked sent, and the audit row is
written. No log line names a recipient or a subject."""

import http.client
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core import audit

from . import agent_send, drafts
from .actions import lock_connection
from .draft_send import ADD_SOMEONE
from .models import MailDraft, MailMessage
from .providers.base import ProviderError, SendUnconfirmed
from .sync import file_sent, send_via_provider

logger = logging.getLogger(__name__)
Status = MailDraft.Status
#: The header the draft's key travels in, as agent replies' does (Graph lower-cases it).
MARKER = agent_send.MARKER.lower()
#: How far before the claim a Retry looks in Sent mail for the draft's key.
LOOK_BACK = timedelta(minutes=10)


def key_of(draft):
    return f"draft-{draft.pk}"


def _claim(user, draft):
    """open -> sending under the draft's lock, the mailbox checked again on
    its locked row. Returns the claim's stamp; raises Refused."""
    with transaction.atomic():
        fresh = drafts.lock(user, draft.pk)
        if fresh.status != Status.OPEN:
            raise agent_send.Refused(drafts.ALREADY_SENT)
        stop = agent_send.blocked(lock_connection(fresh.connection))
        if stop:
            raise agent_send.Refused(stop)
        claimed_at = timezone.now()
        MailDraft.objects.filter(pk=fresh.pk, status=Status.OPEN).update(
            status=Status.SENDING, updated_at=claimed_at
        )
    return claimed_at


def _reopen(draft, claimed_at):
    MailDraft.objects.filter(pk=draft.pk, status=Status.SENDING, updated_at=claimed_at).update(
        status=Status.OPEN, updated_at=timezone.now()
    )


def send(user, draft, connection):
    """Send `user`'s own open Alfred-only draft from `connection`. Returns
    (filed Email or None, its mailbox copy's id or None, the provider's id).
    Raises agent_send.Refused (nothing went) or agent_send.Unconfirmed."""
    if not (draft.to or draft.cc):
        raise agent_send.Refused(ADD_SOMEONE)
    claimed_at = _claim(user, draft)
    to = [address for _, address in draft.to]
    cc = [address for _, address in draft.cc]
    try:
        message = send_via_provider(
            connection,
            to=to,
            cc=cc,
            subject=draft.subject,
            body=draft.text,
            html=draft.html,
            # SOC2:API-08 the draft's key travels with the message: a Retry finds it in Sent
            headers={MARKER: key_of(draft)},
        )
    except (SendUnconfirmed, TimeoutError, ConnectionError, http.client.HTTPException):
        # It may have gone: left sending, never reopened here.
        logger.warning("draft send unconfirmed for connection %s", connection.pk)
        raise agent_send.Unconfirmed() from None
    except ProviderError as exc:
        logger.warning("draft send refused for connection %s: %s", connection.pk, exc.status)
        _reopen(draft, claimed_at)
        raise agent_send.Refused(agent_send._sentence(connection, exc)) from None
    now = timezone.now()
    email = None
    with transaction.atomic():
        marked = bool(
            MailDraft.objects.filter(
                pk=draft.pk, status=Status.SENDING, updated_at=claimed_at
            ).update(status=Status.SENT, sent_at=now, updated_at=now)
        )
        try:
            # The email has gone: filing its copy is best effort, in a savepoint.
            with transaction.atomic():
                email = file_sent(
                    connection,
                    message,
                    to=to,
                    cc=cc,
                    subject=draft.subject,
                    body=draft.text,
                    customer=draft.customer,
                    account=draft.account,
                )
        except Exception as exc:  # noqa: BLE001 - the email has gone; the send stands
            logger.warning(
                "filing a sent draft failed for connection %s: %s",
                connection.pk,
                type(exc).__name__,
            )
        row = MailMessage.objects.filter(email=email).first() if email is not None else None
        if marked:
            placeholder = draft.message_id
            MailDraft.objects.filter(pk=draft.pk).update(message=row, sent_email=email)
            # The Drafts row showed the draft; the sent copy replaces it.
            if placeholder and (row is None or placeholder != row.pk):
                MailMessage.objects.filter(
                    pk=placeholder, folder=MailMessage.Folder.DRAFTS
                ).delete()
        # SOC2:LOG-01 mail left the building through a credential we hold
        audit.record(
            "mailbox.sent",
            actor=user,
            organisation=connection.organisation,
            target=row or draft,
            target_repr=f"Draft {draft.pk}",
            metadata={
                "kind": draft.kind,
                "to": to,
                "cc": cc,
                "bcc_count": 0,
                "subject": draft.subject,
                "attachments": 0,
                "draft": draft.pk,
                "email": email.pk if email is not None else None,
                "provider": connection.provider,
            },
        )
    provider_id = email.provider_message_id if email is not None else message.provider_id
    return email, (row.pk if row is not None else None), provider_id


def settle_unconfirmed(user, draft, connection):
    """A draft left sending (its send went unanswered): sent when Sent mail
    holds a message with its key (marked sent, no second send), else reopened
    for a fresh send. Returns (filed Email or None, its mailbox copy's id or
    None, the provider's id) when found, else None. Raises Refused when the
    mailbox can't be read."""
    found = agent_send.find(connection, key=key_of(draft), since=draft.updated_at - LOOK_BACK)
    now = timezone.now()
    if found is None:
        MailDraft.objects.filter(pk=draft.pk, status=Status.SENDING).update(
            status=Status.OPEN, updated_at=now
        )
        return None
    from services.customers.models import Email

    email = Email.objects.filter(pk=found.email_id).first() if found.email_id else None
    MailDraft.objects.filter(pk=draft.pk, status=Status.SENDING).update(
        status=Status.SENT, sent_at=now, updated_at=now, sent_email=email
    )
    return email, found.message_id, found.provider_id
