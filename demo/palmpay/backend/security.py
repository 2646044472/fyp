import ipaddress
import os
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from .settings import normalize_origin


CREDENTIAL_ROUTES = frozenset({
    '/api/auth/login', '/api/auth/register', '/api/merchant/session', '/api/kiosk/session',
    '/api/pad/session', '/api/pad/capture',
    '/api/merchant/enrollments', '/api/merchant/enrollments/customers',
})


class LoginLimiter:
    def __init__(self, limit: int = 8, window_seconds: int = 60,
                 capacity: int = 4096, clock: Callable[[], float] = time.monotonic):
        self.limit, self.window_seconds, self.capacity = limit, window_seconds, capacity
        self.clock = clock
        self.windows: OrderedDict[tuple[str, str], tuple[float, int]] = OrderedDict()
        self.lock = threading.Lock()

    def clear(self):
        with self.lock:
            self.windows.clear()

    def consume(self, client: str, route: str) -> int:
        now = self.clock()
        key = (client, route)
        with self.lock:
            started, count = self.windows.get(key, (now, 0))
            if now - started >= self.window_seconds:
                started, count = now, 0
            if key not in self.windows and len(self.windows) >= self.capacity:
                self.windows.popitem(last=False)
            self.windows[key] = (started, count + 1)
            self.windows.move_to_end(key)
            if count >= self.limit:
                return max(1, math.ceil(started + self.window_seconds - now))
        return 0


def trusted_origin(origin: str, scheme: str, host: str, public_origin: str | None) -> bool:
    try:
        expected = public_origin or normalize_origin(f'{scheme}://{host}')
        return normalize_origin(origin) == expected
    except ValueError:
        return False


LAN = tuple(ipaddress.ip_network(network) for network in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
))


def secure_pilot_transport(request, public_origin):
    """Require TLS, a known HTTPS authority and a private peer, even before login."""
    try:
        address = ipaddress.ip_address(request.client.host)
    except (AttributeError, ValueError):
        return False
    return bool(os.getenv("PALMPAY_SECURE_COOKIES") == "1"
                and any(address in network for network in LAN)
                and request.url.scheme == "https" and public_origin and public_origin.startswith("https://")
                and trusted_origin(public_origin, "https", request.headers.get("host", ""), None))


def pilot_same_origin(request, public_origin):
    origin = request.headers.get("origin")
    return bool(public_origin and request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
                and (request.method == "GET" and not origin or origin == public_origin))
