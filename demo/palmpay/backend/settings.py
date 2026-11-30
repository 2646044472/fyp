import os
from dataclasses import dataclass
from urllib.parse import urlsplit


def normalize_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password or parsed.path not in ('', '/')
            or parsed.query or parsed.fragment or any(char.isspace() for char in value)):
        raise ValueError('Use an HTTP or HTTPS origin without a path or credentials.')
    host = parsed.hostname.lower()
    if ':' in host:
        host = f'[{host}]'
    port = parsed.port
    suffix = f':{port}' if port and port != {'http':80, 'https':443}[parsed.scheme] else ''
    return f'{parsed.scheme}://{host}{suffix}'


@dataclass(frozen=True)
class PilotSettings:
    funds_mode: str = 'simulated'
    public_origin: str | None = None

    def __post_init__(self):
        if self.funds_mode != 'simulated':
            raise ValueError('PalmPay supports simulated funds only. Live money is not configured.')
        if self.public_origin:
            object.__setattr__(self, 'public_origin', normalize_origin(self.public_origin))

    @classmethod
    def from_env(cls):
        return cls(funds_mode=os.getenv('PALMPAY_FUNDS_MODE', 'simulated'),
                   public_origin=os.getenv('PALMPAY_PUBLIC_ORIGIN') or None)
