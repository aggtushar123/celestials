"""The two kinds of record a scorecard scores, behind one set of questions.

Resolution, publish, preview and the nightly re-score each need to ask the same
four things — what model, which rows make up a tenant's book, which of those a
person may open, and how to load the inputs — and the answers differ between
Organizations and Accounts in ways that are easy to get subtly wrong if every
module branches for itself. An Account has no `organisation` column (it reaches
its tenant through the Organizations it belongs to), no archive or churn flag,
and its own annotation for the two inputs that cost a query.

So the branching lives here, once.
"""

from services.customers.models import (
    Account,
    Customer,
    with_account_health_inputs,
    with_health_inputs,
)
from services.customers.scoping import live_customers, visible_accounts, visible_customers

from . import catalogue


def model_for(record_type):
    return Account if record_type == catalogue.ACCOUNT else Customer


def tenant_records(actor, record_type):
    """Every record of this type `actor` may open, archived and churned included."""
    if record_type == catalogue.ACCOUNT:
        return visible_accounts(actor)
    return visible_customers(actor)


def book(actor, record_type):
    """The records a scorecard is judged on: `live_customers` for Organizations.

    Accounts have no archive or churn state of their own, so their book is
    every Account the actor may open.
    """
    if record_type == catalogue.ACCOUNT:
        return visible_accounts(actor)
    return live_customers(actor)


def with_inputs(queryset, record_type, *, needs):
    if record_type == catalogue.ACCOUNT:
        return with_account_health_inputs(queryset, needs=needs)
    return with_health_inputs(queryset, needs=needs)


def tenants_of(record_type, record_ids):
    """`{record_id: organisation_id}`, in one query.

    An Organization names its tenant. An Account names it through its link
    table: every Organization an Account belongs to is in one tenant
    (`AccountSerializer.validate_customer_ids`), so any link answers. An
    Account with no links belongs to no tenant and is absent.
    """
    record_ids = list(record_ids)
    if not record_ids:
        return {}
    if record_type == catalogue.ACCOUNT:
        links = Account.customers.through.objects.filter(account_id__in=record_ids)
        return dict(links.values_list("account_id", "customer__organisation_id"))
    return dict(Customer.objects.filter(pk__in=record_ids).values_list("pk", "organisation_id"))
