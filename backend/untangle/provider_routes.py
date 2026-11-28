"""Public, provider-scoped cancellation routes and their shared cache."""
import re
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from .models import ProviderCancellationRoute as routes
from .security import now

HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.I)
PRIVATE_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".test")
ROUTE_WORDS = set("account accounts billing cancellation options policy terms settings subscription subscriptions membership memberships manage management plan plans my profile user dashboard services service auto renewal renewals preferences payment payments overview details help support customer portal cancel information info".split())
ACTION_WORDS = {"cancel", "confirm", "terminate", "unsubscribe", "disable", "stop", "delete", "end", "accept", "checkout", "purchase", "save", "apply", "execute", "action", "logout"}
SHARED_HOSTS = {"www", "app", "account", "accounts", "billing", "member", "members", "my", "subscription", "subscriptions"}
COUNTRY_NAMESPACES = {"ac", "co", "com", "edu", "gov", "net", "org"}


def scoped_url(value, provider):
    if not isinstance(value, str) or len(value) > 300 or re.search(r"[\\\s?#%\x00-\x1f\x7f]", value):
        return None
    try:
        url, expected = urlsplit(value), urlsplit(provider)
        host = url.hostname or ""
        if (url.scheme != "https" or expected.scheme != "https" or url.username is not None
                or url.password is not None or url.port not in (None, 443) or expected.port not in (None, 443)
                or host != expected.hostname or not HOST.fullmatch(host) or host.endswith(PRIVATE_SUFFIXES)):
            return None
    except ValueError:
        return None
    path = url.path or "/"
    if path != "/" and not re.fullmatch(r"(?:/[a-zA-Z0-9][a-zA-Z0-9._-]*)+/?", path):
        return None
    return f"https://{host}{path}"


def public_route(value, provider):
    url = scoped_url(value, provider)
    if not url:
        return None
    segments = urlsplit(url).path.lower().strip("/").split("/")
    for segment in segments:
        words = set(re.split(r"[-_]", segment))
        if not words <= ROUTE_WORDS or words & ACTION_WORDS:
            return None
    return url


def cacheable_url(value, provider):
    url = public_route(value, provider)
    if not url:
        return None
    labels = urlsplit(url).hostname.split(".")
    suffix_size = 2 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in COUNTRY_NAMESPACES else 1
    subdomains = labels[:-(suffix_size + 1)]
    return url if not subdomains or len(subdomains) == 1 and subdomains[0] in SHARED_HOSTS else None


async def get_cached_cancel_url(db, domain):
    value = await db.scalar(select(routes.c.route_url).where(routes.c.provider_domain == domain,
                                                           routes.c.verification_status == "verified"))
    return cacheable_url(value, f"https://{domain}")


async def save_cached_cancel_url(db, domain, url):
    if not (url := cacheable_url(url, f"https://{domain}")):
        return
    at = now()
    statement = insert(routes).values(provider_domain=domain, route_url=url, verification_status="verified",
                                      success_count=1, failure_count=0, last_verified_at=at, created_at=at, updated_at=at)
    await db.execute(statement.on_conflict_do_update(index_elements=[routes.c.provider_domain], set_={
        "route_url": url, "verification_status": "verified", "success_count": routes.c.success_count + 1,
        "last_verified_at": at, "updated_at": at,
    }))


async def invalidate_cached_cancel_url(db, domain, url):
    await db.execute(update(routes).where(routes.c.provider_domain == domain, routes.c.route_url == url).values(
        verification_status="stale", failure_count=routes.c.failure_count + 1, updated_at=now(),
    ))
