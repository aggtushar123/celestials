"""The Alfred workspace: the whole demo book with the team's own people.

The same seeders as seed_demo, in the same order, under the Alfred cast
(services.accounts.demo_cast). The cast is fixed, one person per seat, in
every demo (owner, 2026-10-18):

- Tushar: Admin, Leadership (Alice's place). Everyone reports to him.
- Jesh: CSM, Customer Success. Owns every customer (Carl's book and Dana's).
- Faiz: Sales. Every customer's sales owner (Raj's place).
- Priya Nair: Engineering. Every customer's engineering owner.
- Mei Tanaka: Analytics. Every customer's analytics owner.

Each holds a role of their own name (Admin and CSM are the system roles;
Sales, Engineering and Analytics are made here, with no capabilities). An
Alfred seeded with the earlier cast (Faiz and Jesh as CSMs splitting the
book, Raj in sales) moves to this one on the next run: the book goes to
Jesh, Faiz becomes sales, Raj is deactivated. Every person's password is
ALFEE_DEMO_PASSWORD; the command refuses to run without one of at least 12
characters, so no default password reaches a deployment. Idempotent, like
seed_demo.

Tushar, Faiz and Jesh have real mailboxes on the team's Microsoft 365
tenant (WORKSPACE_DOMAIN); Priya and Mei stay demo people. Until 2026-11-20
they were on a Google Workspace (tryalfred.onworkspace.com) that expired;
`_move_to_microsoft` renames those three in place, keeping their books,
history and roles. The domain is seeded pending: onmicrosoft.com takes no
DNS record, so Alfred staff verify it from the platform portal. The
workspace was called Alfee until 2026-10-17; a database that still holds
Alfee is renamed in place (`_move_from_alfee`), keeping every Slack and
Jira link, mailbox and record. The command, its job and the
ALFEE_DEMO_PASSWORD secret keep the old name.

    ALFEE_DEMO_PASSWORD=... python manage.py seed_alfee
"""

import os

from django.core.management.base import CommandError
from django.db import transaction

from services.accounts import demo_cast
from services.accounts.models import Organisation, Role, User
from services.identity import domains
from services.identity.models import OrganizationDomain

from .seed_demo import Command as SeedDemo

ORG_NAME = "Alfred"
FORMER_NAME = "Alfee"
WORKSPACE_DOMAIN = "tryalfred.onmicrosoft.com"
MIN_PASSWORD = 12

TUSHAR = f"tusharaggarwal@{WORKSPACE_DOMAIN}"
JESH = f"jeshsanghvi@{WORKSPACE_DOMAIN}"
FAIZ = f"mohdfaiz@{WORKSPACE_DOMAIN}"
#: Each seat's earlier addresses, newest first: the expired Google Workspace,
#: then Alfee. A database holding one is renamed in place, never duplicated.
FORMER_EMAILS = {
    TUSHAR: ("tushar@tryalfred.onworkspace.com", "tushar@alfee.io"),
    JESH: ("jesh@tryalfred.onworkspace.com", "jesh@alfee.io"),
    FAIZ: ("faiz@tryalfred.onworkspace.com", "faiz@alfee.io"),
}
PRIYA = "priya@alfee.io"
MEI = "mei@alfee.io"
#: Acme's people as Alfred's: Carl's and Dana's books both go to Jesh, the
#: one CSM; Raj's sales seat is Faiz's.
PEOPLE = {
    "alice@acme.io": {"email": TUSHAR, "name": "Tushar"},
    "carl@acme.io": {"email": JESH, "name": "Jesh"},
    "dana@acme.io": {"email": JESH, "name": "Jesh"},
    "raj@acme.io": {"email": FAIZ, "name": "Faiz"},
    "priya@acme.io": {"email": PRIYA, "name": "Priya Nair"},
    "mei@acme.io": {"email": MEI, "name": "Mei Tanaka"},
}

#: Everyone reports to Tushar (Dana reports to Carl in Acme; here both are Jesh).
REPORTS_TO = {"dana@acme.io": "alice@acme.io"}

#: The fixed seats: (email, role name, function, the function they own on
#: every customer or None). Admin and CSM are the system roles.
CAST = (
    (TUSHAR, "Admin", User.Function.LEADERSHIP, None),
    (JESH, "CSM", User.Function.CS, None),
    (FAIZ, "Sales", User.Function.SALES, User.Function.SALES),
    (PRIYA, "Engineering", User.Function.ENGINEERING, User.Function.ENGINEERING),
    (MEI, "Analytics", User.Function.ANALYTICS, User.Function.ANALYTICS),
)
#: Earlier casts' people with no seat now: deactivated, their logins kept.
RETIRED = ("raj@alfee.io",)


class Command(SeedDemo):
    help = "Seeds the Alfred workspace: the demo book with the team's people (idempotent)."
    org_name = ORG_NAME

    def handle(self, *args, **options):
        password = os.environ.get("ALFEE_DEMO_PASSWORD", "")
        if len(password) < MIN_PASSWORD:
            raise CommandError(
                f"Set ALFEE_DEMO_PASSWORD (at least {MIN_PASSWORD} characters) first."
            )
        self._move_from_alfee()
        self._move_to_microsoft()
        cast = {"password": password, "people": PEOPLE, "reports_to": REPORTS_TO}
        with demo_cast.using(cast):
            super().handle(*args, **options)
        self._fixed_cast()
        self._claim_domain()

    @transaction.atomic
    def _fixed_cast(self):
        """One person per seat (owner, 2026-10-18): each holds the role of
        their seat, the CSM owns every customer, and every other seat owns its
        function on every customer. Retired people are deactivated."""
        from services.customers.models import Customer
        from services.knowledge.models import FunctionOwner

        org = Organisation.objects.get(name=ORG_NAME)
        org.ensure_system_roles()
        people = {}
        for email, role_name, function, _owns in CAST:
            user = User.objects.get(email=email, organisation=org)
            role = Role.objects.filter(organisation=org, name=role_name).first()
            if role is None:
                role = Role.objects.create(
                    organisation=org, name=role_name, slug=role_name.lower(), permissions=[]
                )
            if user.role_id != role.pk or user.function != function or not user.is_active:
                user.role, user.function, user.is_active = role, function, True
                user.save(update_fields=["role", "function", "is_active"])
            people[email] = user
        customers = Customer.objects.filter(organisation=org)
        customers.exclude(owner=people[JESH]).update(owner=people[JESH])
        for email, _role, _function, owns in CAST:
            if owns is None:
                continue
            for customer in customers:
                FunctionOwner.objects.update_or_create(
                    customer=customer, function=owns, defaults={"user": people[email]}
                )
        retired = User.objects.filter(organisation=org, email__in=RETIRED)
        FunctionOwner.objects.filter(user__in=retired).delete()
        gone = retired.filter(is_active=True).update(is_active=False)
        self.stdout.write(
            f"fixed cast: {len(people)} seats, {customers.count()} customers, {gone} retired"
        )

    @transaction.atomic
    def _move_from_alfee(self):
        """Rename the Alfee workspace and its Workspace people in place, once."""
        org = Organisation.objects.filter(name=FORMER_NAME).first()
        if org is None or Organisation.objects.filter(name=ORG_NAME).exists():
            return
        org.name = ORG_NAME
        org.save(update_fields=["name"])
        self.stdout.write(f"renamed {FORMER_NAME} to {ORG_NAME}")
        for person in PEOPLE.values():
            new = person["email"]
            old = FORMER_EMAILS.get(new, (None, f"{new.split('@')[0]}@alfee.io"))[-1]
            if new == old or User.objects.filter(email=new).exists():
                continue
            if User.objects.filter(email=old, organisation=org).update(email=new):
                self.stdout.write(f"{old} is now {new}")

    @transaction.atomic
    def _move_to_microsoft(self):
        """Rename the three real seats off the expired Google Workspace, once."""
        org = Organisation.objects.filter(name=ORG_NAME).first()
        if org is None:
            return
        for new, former in FORMER_EMAILS.items():
            if User.objects.filter(email=new).exists():
                continue
            for old in former:
                if User.objects.filter(email=old, organisation=org).update(email=new):
                    self.stdout.write(f"{old} is now {new}")
                    break

    def _claim_domain(self):
        """The Workspace domain, pending until staff verify it."""
        org = Organisation.objects.get(name=ORG_NAME)
        _, created = OrganizationDomain.objects.get_or_create(
            organisation=org,
            domain=WORKSPACE_DOMAIN,
            defaults={"verification_token": domains.new_token(), "is_primary": True},
        )
        if created:
            self.stdout.write(f"claimed {WORKSPACE_DOMAIN} (pending staff verification)")
