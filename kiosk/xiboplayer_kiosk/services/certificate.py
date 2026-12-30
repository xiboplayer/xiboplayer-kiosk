"""Check that this computer trusts the certificate of the CMS.

The players refuse a server whose certificate the system does not trust.
Without this check the person who types the address only sees a screen that
never connects. The check opens one TLS connection and sends nothing on it.

It uses the certificates of the system, the same ones that the players use.
"""

from __future__ import annotations

import enum
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit

INSTALL_COMMAND = "sudo /usr/share/xiboplayer-kiosk/xibo-trust-certificate.sh FILE"

# Codes of OpenSSL (x509_vfy.h).
_NOT_YET_VALID = 9
_EXPIRED = 10
_WRONG_NAME = (62, 64)


class Outcome(enum.Enum):
    TRUSTED = "trusted"
    REFUSED = "refused"  # the players will not connect
    UNKNOWN = "unknown"  # no answer, or no certificate to look at


@dataclass(frozen=True)
class Check:
    outcome: Outcome
    host: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        # A refusal always tells which server and why.
        if self.outcome is Outcome.REFUSED and not (self.host and self.reason):
            raise ValueError("a refused certificate needs a host and a reason")


def _reason(error: ssl.SSLCertVerificationError) -> str:
    code = error.verify_code
    if code == _EXPIRED:
        return "it has expired"
    if code == _NOT_YET_VALID:
        return "it is not valid yet; check the date and time of this computer"
    if code in _WRONG_NAME:
        return "it was made for another address"
    return "it is self-signed or signed by an authority that this computer does not know"


def check(url: str, timeout: float = 8.0, context: ssl.SSLContext | None = None) -> Check:
    """Look at the certificate of ``url``. Never raises for a bad address or network."""
    try:
        parts = urlsplit(url.strip())
        host, port = parts.hostname or "", parts.port or 443
    except ValueError:
        return Check(Outcome.UNKNOWN)
    if parts.scheme.lower() != "https" or not host:
        return Check(Outcome.UNKNOWN, host)
    context = context or ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as plain:
            with context.wrap_socket(plain, server_hostname=host):
                return Check(Outcome.TRUSTED, host)
    except ssl.SSLCertVerificationError as error:
        return Check(Outcome.REFUSED, host, _reason(error))
    except (OSError, ValueError):
        # ssl.SSLError is an OSError; ValueError covers names that IDNA refuses.
        return Check(Outcome.UNKNOWN, host)


def message(result: Check) -> str:
    """What to tell the person, or an empty text when there is nothing to tell."""
    if result.outcome is not Outcome.REFUSED:
        return ""
    return (
        f"The settings are saved, but this computer does not accept the certificate of "
        f"{result.host}: {result.reason}.\n\n"
        f"The player will not connect until this is solved. If the certificate is your own, "
        f"an administrator can install it:\n\n{INSTALL_COMMAND}"
    )
