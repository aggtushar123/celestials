"""The waitlist token: a secret the site holds, a hash the database keeps.

Same shape as the public survey link (services/surveys/tokens.py) and for
the same reason — the thank-you page has to say "this feedback is from
that signup" without an email address or a database id travelling in a
URL, where it would land in browser history, in a shared link, and in
every analytics tool the page ever gains.

`new_token` is called once, when a signup is created; the raw value is
returned to the caller that one time and never stored. Everything
afterwards looks the row up by SHA-256 only.
"""

import hashlib
import secrets

#: 32 bytes, URL-safe: 43 characters. Long enough that guessing is not a
#: threat model, so the lookup needs no extra rate limit of its own beyond
#: the per-IP one every public route carries.
TOKEN_BYTES = 32

#: A real token is 43 characters. Anything far longer is not worth hashing,
#: so the view can reject it before touching the database.
MAX_TOKEN_LENGTH = 100


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
