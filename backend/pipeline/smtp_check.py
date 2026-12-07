"""Optional SMTP RCPT check (off by default; enable with --smtp).

Per domain: ONE connection to the best MX host, EHLO, MAIL FROM:<>, then RCPT TO
for a random probe address (catch-all test) and for the candidate addresses,
then RSET and QUIT. DATA is never issued, so no email is ever sent.

If the first connection cannot be made (most home/cloud networks block outbound
port 25), the whole SMTP phase aborts and logs "port 25 blocked".
"""

from __future__ import annotations

import logging
import secrets
import smtplib
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

SMTP_TIMEOUT_S = 10.0
RCPT_INTERVAL_S = 1.0  # pause between RCPT commands on one connection
DOMAIN_INTERVAL_S = 5.0  # pause between domains
MAX_RCPT_PER_DOMAIN = 20


class Port25Blocked(RuntimeError):
    pass


class _NoDataSMTP(smtplib.SMTP):
    """smtplib.SMTP with every message-sending command disabled."""

    def data(self, msg):  # noqa: D401
        raise RuntimeError("DATA is never allowed: this tool does not send email")

    def sendmail(self, *args, **kwargs):
        raise RuntimeError("sendmail is never allowed: this tool does not send email")

    def send_message(self, *args, **kwargs):
        raise RuntimeError("send_message is never allowed: this tool does not send email")


@dataclass
class SmtpDomainResult:
    domain: str
    mx_host: str
    catch_all: bool | None = None
    results: dict[str, str] = field(default_factory=dict)  # address -> accepted | rejected | tempfail
    error: str | None = None


def _classify(code: int) -> str:
    if code in (250, 251):
        return "accepted"
    if 500 <= code < 600:
        return "rejected"
    return "tempfail"


def check_domain(
    domain: str,
    mx_host: str,
    addresses: list[str],
    *,
    port: int = 25,
    timeout: float = SMTP_TIMEOUT_S,
    sleep: Callable[[float], None] = time.sleep,
    rcpt_interval: float = RCPT_INTERVAL_S,
    helo_name: str | None = None,
) -> SmtpDomainResult:
    """RCPT-check `addresses` on one connection. Raises Port25Blocked if unreachable."""
    result = SmtpDomainResult(domain, mx_host)
    try:
        smtp = _NoDataSMTP(mx_host, port, local_hostname=helo_name, timeout=timeout)
    except (OSError, smtplib.SMTPException, socket.timeout) as exc:
        raise Port25Blocked(f"{mx_host}:{port} unreachable ({exc.__class__.__name__})") from exc

    try:
        smtp.ehlo_or_helo_if_needed()
        code, _ = smtp.mail("")  # null reverse-path: MAIL FROM:<>
        if code >= 400:
            result.error = f"MAIL FROM refused ({code})"
            return result
        probe = f"proofr-probe-{secrets.token_hex(6)}@{domain}"
        code, _ = smtp.rcpt(probe)
        probe_status = _classify(code)
        result.catch_all = probe_status == "accepted" if probe_status != "tempfail" else None
        for address in addresses[:MAX_RCPT_PER_DOMAIN]:
            sleep(rcpt_interval)
            code, _ = smtp.rcpt(address)
            result.results[address] = _classify(code)
        smtp.rset()
    except (smtplib.SMTPException, OSError) as exc:
        result.error = f"{exc.__class__.__name__}: {exc}"
    finally:
        try:
            smtp.quit()
        except (smtplib.SMTPException, OSError):
            smtp.close()
    return result


def run_smtp_checks(
    jobs: list[tuple[str, str, list[str]]],
    *,
    port: int = 25,
    sleep: Callable[[float], None] = time.sleep,
    domain_interval: float = DOMAIN_INTERVAL_S,
    rcpt_interval: float = RCPT_INTERVAL_S,
    timeout: float = SMTP_TIMEOUT_S,
) -> tuple[str, list[SmtpDomainResult]]:
    """jobs: (domain, mx_host, addresses). Returns (summary, results)."""
    results: list[SmtpDomainResult] = []
    for i, (domain, mx_host, addresses) in enumerate(jobs):
        if i:
            sleep(domain_interval)
        try:
            results.append(check_domain(
                domain, mx_host, addresses, port=port, sleep=sleep, rcpt_interval=rcpt_interval, timeout=timeout,
            ))
        except Port25Blocked as exc:
            log.warning("port 25 blocked: %s; aborting SMTP checks", exc)
            return "port 25 blocked", results
    return f"ran on {len(results)} domain(s)", results
