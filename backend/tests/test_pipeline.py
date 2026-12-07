"""Email pipeline tests. Fully offline: httpx.MockTransport, monkeypatched DNS,
a fake clock, and a local aiosmtpd server. All domains use the .example TLD."""

import json
import logging
import socket
from types import SimpleNamespace

import dns.name
import dns.resolver
import httpx
import pytest
from aiosmtpd.controller import Controller
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.database import init_db
from app.models import EmailSighting, Founder, Startup
from pipeline import mx as mx_module
from pipeline.candidates import PATTERN_PRIORS, candidates_for, infer_pattern, split_name
from pipeline.crawl import USER_AGENT, Crawler, classify_address, extract_addresses
from pipeline.mx import MxResult, classify_provider, lookup_mx
from pipeline.report import render
from pipeline.run_emails import run_pipeline
from pipeline.smtp_check import _NoDataSMTP, check_domain, run_smtp_checks
from pipeline.status import build_evidence, decide

DOMAIN = "acme.example"


# =========================================================================
# Helpers
# =========================================================================
class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FakeSite:
    """URL -> (status, body, headers). Records every request with the fake time."""

    def __init__(self, pages, clock):
        self.pages = pages
        self.clock = clock
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append((url, request.headers.get("user-agent"), self.clock()))
        status, body, headers = self.pages.get(url, (404, "not found", {}))
        headers = {"content-type": "text/html; charset=utf-8", **headers}
        return httpx.Response(status, text=body, headers=headers)

    @property
    def urls(self):
        return [u for u, _, _ in self.requests]


def make_crawler(pages):
    clock = FakeClock()
    site = FakeSite(pages, clock)
    client = httpx.Client(transport=httpx.MockTransport(site))
    return Crawler(client, sleep=clock.sleep, clock=clock), site, clock


ROBOTS_OPEN = (200, "User-agent: *\nAllow: /\n", {"content-type": "text/plain"})


# =========================================================================
# MX (monkeypatched DNS)
# =========================================================================
def fake_mx(*hosts):
    return [SimpleNamespace(preference=10 * (i + 1), exchange=dns.name.from_text(h)) for i, h in enumerate(hosts)]


@pytest.mark.parametrize(
    ("hosts", "provider"),
    [
        (("aspmx.l.google.com.", "alt1.aspmx.l.google.com."), "google"),
        (("acme-example.mail.protection.outlook.com.",), "microsoft"),
        (("mx.zoho.in.", "mx2.zoho.in."), "zoho"),
        (("mail.acme.example.",), "other"),
    ],
)
def test_mx_lookup_and_provider(monkeypatch, hosts, provider):
    calls = []

    def resolve(name, rdtype, lifetime=None):
        calls.append((name, rdtype))
        return list(reversed(fake_mx(*hosts)))  # unsorted on purpose

    monkeypatch.setattr(dns.resolver, "resolve", resolve)
    result = lookup_mx(DOMAIN)
    assert result.ok and result.provider == provider
    assert result.hosts[0] == hosts[0].rstrip(".")  # best preference first
    assert calls == [(DOMAIN, "MX")]


@pytest.mark.parametrize(
    ("exc", "message"),
    [(dns.resolver.NXDOMAIN(), "NXDOMAIN"), (dns.resolver.NoAnswer(), "no MX records")],
)
def test_mx_failures(monkeypatch, exc, message):
    def resolve(*args, **kwargs):
        raise exc

    monkeypatch.setattr(dns.resolver, "resolve", resolve)
    result = lookup_mx(DOMAIN)
    assert not result.ok and message in result.error and result.provider is None


def test_null_mx_means_no_mail(monkeypatch):
    monkeypatch.setattr(dns.resolver, "resolve", lambda *a, **k: [SimpleNamespace(preference=0, exchange=dns.name.root)])
    assert not lookup_mx(DOMAIN).ok


def test_classify_provider_does_not_match_lookalikes():
    assert classify_provider(["mx.notgoogle.com"]) == "other"


# =========================================================================
# Candidates and pattern inference
# =========================================================================
def test_pattern_priors_are_documented_assumptions():
    source = open(mx_module.__file__.replace("mx.py", "candidates.py"), encoding="utf-8").read()
    assert "ASSUMPTIONS" in source and "NOT measured" in source
    assert set(PATTERN_PRIORS) == {"first", "first.last", "firstl", "f.last", "first_last", "last"}


def test_candidates_cover_all_patterns_and_normalise_names():
    cands = candidates_for("Dr. José Núñez", DOMAIN)
    assert {c.address for c in cands} == {
        f"jose@{DOMAIN}", f"jose.nunez@{DOMAIN}", f"josen@{DOMAIN}",
        f"j.nunez@{DOMAIN}", f"jose_nunez@{DOMAIN}", f"nunez@{DOMAIN}",
    }
    assert cands[0].pattern == "first"  # highest prior when there is no evidence


def test_candidates_preferred_pattern_ranked_first():
    cands = candidates_for("Asha Rao", DOMAIN, preferred=["f.last"])
    assert cands[0].address == f"a.rao@{DOMAIN}"


def test_initial_only_surname():
    parts = split_name("Ramanathan R.V.")
    assert (parts.first, parts.last, parts.last_initial) == ("ramanathan", None, "r")
    assert [c.address for c in candidates_for("Ramanathan R.V.", DOMAIN)] == [
        f"ramanathan@{DOMAIN}", f"ramanathanr@{DOMAIN}",
    ]


@pytest.mark.parametrize(
    ("local", "names", "pattern"),
    [
        ("priya.nair", [], "first.last"),
        ("p.nair", [], "f.last"),
        ("priya_nair", [], "first_last"),
        ("priya", [], None),  # ambiguous without a known name
        ("priya", ["Priya Nair"], "first"),
        ("priyan", ["Priya Nair"], "firstl"),
        ("nair", ["Priya Nair"], "last"),
        ("asha.rao+news", ["Asha Rao"], "first.last"),
        ("x.y", [], None),
    ],
)
def test_infer_pattern(local, names, pattern):
    assert infer_pattern(local, names) == pattern


# =========================================================================
# Crawl: extraction, generic vs personal, robots.txt, domain limits, rate
# =========================================================================
@pytest.mark.parametrize(
    ("address", "kind"),
    [
        (f"info@{DOMAIN}", "generic"), (f"Hello@{DOMAIN}", "generic"), (f"careers@{DOMAIN}", "generic"),
        (f"security@{DOMAIN}", "generic"), (f"hr@{DOMAIN}", "generic"), (f"support+billing@{DOMAIN}", "generic"),
        (f"asha@{DOMAIN}", "personal"), (f"priya.nair@{DOMAIN}", "personal"),
    ],
)
def test_generic_vs_personal(address, kind):
    assert classify_address(address) == kind


def test_extract_addresses_from_mailto_and_visible_text_only():
    html = f"""
    <html><body>
      <a href="mailto:Asha@{DOMAIN}?subject=Hi">Email Asha</a>
      <p>Write to careers@{DOMAIN} or priya.nair@{DOMAIN}. Ops: ops&#64;{DOMAIN}</p>
      <p>Our partner: someone@partner.example, cdn: logo@2x.png</p>
      <script>var x = "hidden@{DOMAIN}";</script>
      <a href="mailto:team@mail.{DOMAIN}">team</a>
    </body></html>
    """
    assert extract_addresses(html, "text/html", DOMAIN) == [
        f"asha@{DOMAIN}", f"team@mail.{DOMAIN}", f"careers@{DOMAIN}", f"priya.nair@{DOMAIN}", f"ops@{DOMAIN}",
    ]


def test_crawl_collects_sightings_with_page_urls():
    crawler, site, _ = make_crawler({
        f"https://{DOMAIN}/robots.txt": ROBOTS_OPEN,
        f"https://{DOMAIN}/": (200, f'<a href="mailto:hello@{DOMAIN}">x</a> <a href="/secret">s</a>', {}),
        f"https://{DOMAIN}/team": (200, f"<p>Priya Nair - priya.nair@{DOMAIN}</p>", {}),
        f"https://{DOMAIN}/.well-known/security.txt": (200, f"Contact: mailto:security@{DOMAIN}\n", {"content-type": "text/plain"}),
    })
    result = crawler.crawl(DOMAIN)
    found = {(s.address, s.kind, s.page_url) for s in result.sightings}
    assert found == {
        (f"hello@{DOMAIN}", "generic", f"https://{DOMAIN}/"),
        (f"priya.nair@{DOMAIN}", "personal", f"https://{DOMAIN}/team"),
        (f"security@{DOMAIN}", "generic", f"https://{DOMAIN}/.well-known/security.txt"),
    }
    assert result.pages_fetched == 3
    assert f"https://{DOMAIN}/secret" not in site.urls  # page links are never followed
    page_requests = [u for u in site.urls if not u.endswith("/robots.txt")]
    assert len(page_requests) <= 9


def test_robots_txt_blocks_paths():
    crawler, site, _ = make_crawler({
        f"https://{DOMAIN}/robots.txt": (200, "User-agent: *\nDisallow: /team\nDisallow: /careers\n", {"content-type": "text/plain"}),
        f"https://{DOMAIN}/team": (200, f"priya.nair@{DOMAIN}", {}),
    })
    result = crawler.crawl(DOMAIN)
    assert result.blocked_by_robots == 2
    assert f"https://{DOMAIN}/team" not in site.urls and f"https://{DOMAIN}/careers" not in site.urls
    assert result.sightings == []


def test_robots_txt_for_our_agent_blocks_everything():
    crawler, site, _ = make_crawler({
        f"https://{DOMAIN}/robots.txt": (200, "User-agent: ProofrBot\nDisallow: /\n", {"content-type": "text/plain"}),
    })
    result = crawler.crawl(DOMAIN)
    assert result.blocked_by_robots == 9 and result.pages_fetched == 0
    assert site.urls == [f"https://{DOMAIN}/robots.txt"]


@pytest.mark.parametrize(("status", "blocked"), [(503, 9), (403, 9), (404, 0)])
def test_robots_txt_unreadable(status, blocked):
    crawler, _, _ = make_crawler({f"https://{DOMAIN}/robots.txt": (status, "", {})})
    assert crawler.crawl(DOMAIN).blocked_by_robots == blocked


def test_redirects_followed_only_within_domain():
    crawler, site, _ = make_crawler({
        f"https://{DOMAIN}/robots.txt": ROBOTS_OPEN,
        f"https://{DOMAIN}/": (301, "", {"location": f"https://www.{DOMAIN}/"}),
        f"https://www.{DOMAIN}/robots.txt": ROBOTS_OPEN,
        f"https://www.{DOMAIN}/": (200, f"asha@{DOMAIN}", {}),
        f"https://{DOMAIN}/contact": (302, "", {"location": "https://evil.example/contact"}),
        f"https://{DOMAIN}/about": (302, "", {"location": "https://www.linkedin.com/company/acme"}),
    })
    result = crawler.crawl(DOMAIN)
    assert f"https://www.{DOMAIN}/" in site.urls
    assert not any("evil.example" in u or "linkedin" in u for u in site.urls)
    assert result.off_domain_redirects == 2
    assert [s.page_url for s in result.sightings] == [f"https://www.{DOMAIN}/"]


def test_rate_limit_and_user_agent():
    crawler, site, clock = make_crawler({f"https://{DOMAIN}/robots.txt": ROBOTS_OPEN})
    crawler.crawl(DOMAIN)
    times = [t for _, _, t in site.requests]
    assert len(times) == 10  # robots.txt + 9 pages
    assert all(b - a >= 2.0 for a, b in zip(times, times[1:]))
    assert all(ua == USER_AGENT for _, ua, _ in site.requests)


def test_forbidden_hosts_are_never_crawled():
    crawler, site, _ = make_crawler({})
    for host in ("github.com", "www.linkedin.com"):
        assert crawler.crawl(host).errors
    assert site.urls == []


# =========================================================================
# Status rules
# =========================================================================
def sightings(*pairs):
    from pipeline.crawl import Sighting

    return [Sighting(a, classify_address(a), u) for a, u in pairs]


def test_status_verified_when_exact_address_printed():
    ev = build_evidence(DOMAIN, True, sightings((f"asha.rao@{DOMAIN}", f"https://{DOMAIN}/team")), ["Asha Rao"])
    d = decide("Asha Rao", ev)
    assert (d.status, d.email, d.evidence_url) == ("verified", f"asha.rao@{DOMAIN}", f"https://{DOMAIN}/team")
    assert d.confidence == 0.95


def test_status_verified_even_without_mx():
    ev = build_evidence(DOMAIN, False, sightings((f"asha@{DOMAIN}", f"https://{DOMAIN}/")), ["Asha Rao"])
    assert decide("Asha Rao", ev).status == "verified"


def test_status_likely_from_inferred_pattern():
    ev = build_evidence(DOMAIN, True, sightings((f"priya.nair@{DOMAIN}", f"https://{DOMAIN}/team")), ["Asha Rao"])
    d = decide("Asha Rao", ev)
    assert d.status == "likely" and d.email == f"asha.rao@{DOMAIN}"
    assert 0.5 <= d.confidence <= 0.8
    top = d.candidates[0]
    assert top["evidence"] == [{"address": f"priya.nair@{DOMAIN}", "url": f"https://{DOMAIN}/team"}]
    assert all(c["confidence"] <= 0.1 for c in d.candidates[1:])
    assert d.evidence_url == f"https://{DOMAIN}/team"  # the page the pattern was inferred from


def test_status_likely_needs_mx():
    ev = build_evidence(DOMAIN, False, sightings((f"priya.nair@{DOMAIN}", f"https://{DOMAIN}/team")), ["Asha Rao"])
    d = decide("Asha Rao", ev)
    assert d.status == "unknown" and d.confidence == 0.0 and d.email is None


def test_status_unknown_marks_top_guess():
    ev = build_evidence(DOMAIN, True, sightings((f"info@{DOMAIN}", f"https://{DOMAIN}/")), ["Asha Rao"])
    d = decide("Asha Rao", ev)
    assert d.status == "unknown" and d.email is None
    assert d.candidates[0]["is_guess"] is True
    assert not any(c["is_guess"] for c in d.candidates[1:])
    assert d.confidence == d.candidates[0]["confidence"] < 0.3
    assert [c["rank"] for c in d.candidates] == list(range(1, len(d.candidates) + 1))


def test_generic_addresses_never_infer_a_pattern():
    ev = build_evidence(DOMAIN, True, sightings((f"hello@{DOMAIN}", "u"), (f"careers@{DOMAIN}", "u")), [])
    assert ev.pattern_support == {}


def test_conflicting_patterns_lower_confidence():
    one = build_evidence(DOMAIN, True, sightings((f"priya.nair@{DOMAIN}", "u")), [])
    two = build_evidence(DOMAIN, True, sightings((f"priya.nair@{DOMAIN}", "u"), (f"k.mehta@{DOMAIN}", "u")), [])
    assert decide("Asha Rao", two).confidence < decide("Asha Rao", one).confidence


def test_catch_all_is_never_set_offline():
    for ev in (
        build_evidence(DOMAIN, True, [], []),
        build_evidence(DOMAIN, True, sightings((f"p.nair@{DOMAIN}", "u")), []),
        build_evidence(DOMAIN, None, [], []),
    ):
        assert decide("Asha Rao", ev).status != "catch_all"


# =========================================================================
# End-to-end pipeline (offline)
# =========================================================================
@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'pipe.db').as_posix()}")
    init_db(engine)
    with Session(engine) as session:
        acme = Startup(name="Acme", domain=DOMAIN, source_url=f"https://{DOMAIN}/about")
        beta = Startup(name="Beta", domain="beta.example", source_url="https://news.example.org/beta")
        gamma = Startup(name="Gamma", domain="gamma.example", source_url="https://gamma.example/",
                        generic_email="info@gamma.example")
        session.add_all([acme, beta, gamma])
        session.add_all([
            Founder(name="Asha Rao", startup=acme, source_url=f"https://{DOMAIN}/team",
                    linkedin_url="https://www.linkedin.com/in/example-user"),
            Founder(name="Ravi Iyer", startup=acme, source_url=f"https://{DOMAIN}/team"),
            Founder(name="Meera Patel", startup=beta, source_url="https://news.example.org/beta"),
            Founder(name="Kiran Das", startup=gamma, source_url="https://gamma.example/"),
        ])
        session.commit()
        yield session
    engine.dispose()


PIPELINE_PAGES = {
    f"https://{DOMAIN}/robots.txt": (200, "User-agent: *\nDisallow: /careers\n", {"content-type": "text/plain"}),
    f"https://{DOMAIN}/team": (200, f"<p>Asha: asha.rao@{DOMAIN}</p><p>Priya: priya.nair@{DOMAIN}</p>", {}),
    f"https://{DOMAIN}/contact": (200, f'<a href="mailto:hello@{DOMAIN}">hello</a>', {}),
    "https://beta.example/robots.txt": ROBOTS_OPEN,
    "https://beta.example/": (200, "<p>Welcome to Beta. No addresses here.</p>", {}),
    "https://gamma.example/robots.txt": ROBOTS_OPEN,
}


def fake_lookup(domain):
    if domain == "gamma.example":
        return MxResult(domain, ok=False, error="no MX records")
    return MxResult(domain, ok=True, hosts=["127.0.0.1"], provider="google" if domain == DOMAIN else "zoho")


def test_pipeline_end_to_end(db, tmp_path):
    crawler, site, _ = make_crawler(PIPELINE_PAGES)
    stats = run_pipeline(db, crawler=crawler, lookup=fake_lookup)

    by_name = {f.name: f for f in db.scalars(select(Founder))}
    asha, ravi, meera, kiran = (by_name[n] for n in ("Asha Rao", "Ravi Iyer", "Meera Patel", "Kiran Das"))
    assert (asha.email_status, asha.email, asha.email_evidence_url) == (
        "verified", f"asha.rao@{DOMAIN}", f"https://{DOMAIN}/team")
    assert (ravi.email_status, ravi.email) == ("likely", f"ravi.iyer@{DOMAIN}")
    assert meera.email_status == "unknown" and meera.email is None
    assert json.loads(meera.email_candidates_json)[0]["is_guess"] is True
    assert kiran.email_status == "unknown" and kiran.email_confidence == 0.0

    acme = db.scalar(select(Startup).where(Startup.domain == DOMAIN))
    assert (acme.mx_ok, acme.mx_provider, acme.generic_email) == (True, "google", f"hello@{DOMAIN}")
    sight = {(s.address, s.kind, s.page_url) for s in db.scalars(select(EmailSighting))}
    assert (f"priya.nair@{DOMAIN}", "personal", f"https://{DOMAIN}/team") in sight
    gamma = db.scalar(select(Startup).where(Startup.domain == "gamma.example"))
    assert gamma.generic_email == "info@gamma.example"  # seeded value kept

    assert stats.domains_processed == 3 and stats.mx_ok == 2
    assert stats.providers == {"google": 1, "zoho": 1}
    assert stats.robots_blocked == 1 and stats.personal_found == 2 and stats.generic_found == 1
    assert stats.statuses == {"verified": 1, "likely": 1, "unknown": 2}
    assert stats.smtp == "not run"
    assert not any("linkedin" in u or "github" in u for u in site.urls)

    report = render(stats)
    for line in ("| domains processed | 3 |", "| MX ok | 2 |", "| google | 1 |", "| pages blocked by robots.txt | 1 |",
                 "| personal addresses found | 2 |", "| generic addresses found | 1 |", "| verified | 1 |",
                 "| catch_all | 0 |", "not run"):
        assert line in report


def test_pipeline_rerun_replaces_sightings(db):
    run_pipeline(db, crawler=make_crawler(PIPELINE_PAGES)[0], lookup=fake_lookup)
    run_pipeline(db, crawler=make_crawler(PIPELINE_PAGES)[0], lookup=fake_lookup)
    addresses = [s.address for s in db.scalars(select(EmailSighting))]
    assert len(addresses) == len(set(addresses))


def test_pipeline_keeps_seed_verified_email(db):
    meera = db.scalar(select(Founder).where(Founder.name == "Meera Patel"))
    meera.email, meera.email_status, meera.email_method = "meera@beta.example", "verified", "seed: printed on company page"
    db.commit()
    run_pipeline(db, crawler=make_crawler(PIPELINE_PAGES)[0], lookup=fake_lookup)
    assert (meera.email, meera.email_status) == ("meera@beta.example", "verified")


# =========================================================================
# SMTP (local aiosmtpd server)
# =========================================================================
class RecordingHandler:
    def __init__(self, accept=None):
        self.accept = accept  # None = catch-all
        self.rcpts = []
        self.data_called = False
        self.connections = 0

    async def handle_EHLO(self, server, session, envelope, hostname, responses):
        self.connections += 1
        session.host_name = hostname
        return responses

    async def handle_RCPT(self, server, session, envelope, address, rcpt_options):
        self.rcpts.append(address)
        if self.accept is None or address in self.accept:
            envelope.rcpt_tos.append(address)
            return "250 OK"
        return "550 5.1.1 No such user"

    async def handle_DATA(self, server, session, envelope):
        self.data_called = True
        return "250 OK"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def smtp_server():
    controllers = []

    def start(accept=None):
        handler = RecordingHandler(accept)
        controller = Controller(handler, hostname="127.0.0.1", port=free_port())
        controller.start()
        controllers.append(controller)
        return controller.port, handler

    yield start
    for c in controllers:
        c.stop()


def test_smtp_rcpt_accept_reject_and_no_data(smtp_server):
    port, handler = smtp_server(accept={f"asha.rao@{DOMAIN}"})
    result = check_domain(DOMAIN, "127.0.0.1", [f"asha@{DOMAIN}", f"asha.rao@{DOMAIN}"], port=port, sleep=lambda s: None)
    assert result.catch_all is False
    assert result.results == {f"asha@{DOMAIN}": "rejected", f"asha.rao@{DOMAIN}": "accepted"}
    assert handler.data_called is False
    assert handler.connections == 1
    assert handler.rcpts[0].startswith("proofr-probe-")  # catch-all probe comes first


def test_smtp_catch_all_detected(smtp_server):
    port, handler = smtp_server(accept=None)
    result = check_domain(DOMAIN, "127.0.0.1", [f"asha@{DOMAIN}"], port=port, sleep=lambda s: None)
    assert result.catch_all is True and handler.data_called is False


def test_smtp_port_blocked_aborts_immediately(smtp_server, caplog):
    port, handler = smtp_server(accept=None)
    closed = free_port()
    with caplog.at_level(logging.WARNING):
        summary, results = run_smtp_checks(
            [(DOMAIN, "127.0.0.1", [f"asha@{DOMAIN}"]), ("beta.example", "127.0.0.1", ["m@beta.example"])],
            port=closed, sleep=lambda s: None, timeout=2,
        )
    assert summary == "port 25 blocked" and results == []
    assert "port 25 blocked" in caplog.text
    assert handler.connections == 0


def test_smtp_client_cannot_send():
    smtp = _NoDataSMTP()
    for call in (lambda: smtp.data("x"), lambda: smtp.sendmail("a@x.example", ["b@x.example"], "x"),
                 lambda: smtp.send_message(None)):
        with pytest.raises(RuntimeError):
            call()


def test_smtp_rate_limited_between_rcpts(smtp_server):
    port, _ = smtp_server(accept=None)
    sleeps = []
    check_domain(DOMAIN, "127.0.0.1", [f"a@{DOMAIN}", f"b@{DOMAIN}", f"c@{DOMAIN}"], port=port,
                 sleep=sleeps.append, rcpt_interval=1.0)
    assert sleeps == [1.0, 1.0, 1.0]


def test_pipeline_smtp_catch_all_and_accept(db, smtp_server):
    # Acme: selective server accepts Ravi's first.last; Beta: catch-all.
    acme_port, _ = smtp_server(accept={f"ravi.iyer@{DOMAIN}"})
    run_pipeline(db, crawler=make_crawler(PIPELINE_PAGES)[0], lookup=fake_lookup,
                 smtp=True, smtp_port=acme_port, smtp_sleep=lambda s: None, domains=[DOMAIN])
    ravi = db.scalar(select(Founder).where(Founder.name == "Ravi Iyer"))
    asha = db.scalar(select(Founder).where(Founder.name == "Asha Rao"))
    assert (ravi.email_status, ravi.email, ravi.email_confidence) == ("likely", f"ravi.iyer@{DOMAIN}", 0.85)
    assert asha.email_status == "verified"  # SMTP never touches verified founders

    beta_port, _ = smtp_server(accept=None)
    stats = run_pipeline(db, crawler=make_crawler(PIPELINE_PAGES)[0], lookup=fake_lookup,
                         smtp=True, smtp_port=beta_port, smtp_sleep=lambda s: None, domains=["beta.example"])
    meera = db.scalar(select(Founder).where(Founder.name == "Meera Patel"))
    assert meera.email_status == "catch_all"
    assert "catch-all domains: 1" in stats.smtp


def test_pipeline_smtp_port_blocked_reported(db):
    stats = run_pipeline(db, crawler=make_crawler(PIPELINE_PAGES)[0], lookup=fake_lookup,
                         smtp=True, smtp_port=free_port(), smtp_sleep=lambda s: None,
                         smtp_kwargs={"timeout": 2})
    assert stats.smtp == "port 25 blocked"
    assert "port 25 blocked" in render(stats)
    assert "catch_all" not in stats.statuses
