import smtplib
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Founder, Outreach
from ..schemas import (
    ClaimOut,
    EmailCheckIn,
    EmailCheckOut,
    EmailDraftOut,
    EmailGenerateIn,
    EmailTestSendIn,
    EmailTestSendOut,
    FollowupIn,
    FactUsedOut,
    FollowupOut,
    ProfileFacts,
    UnsupportedOut,
)
from ..services import email_gen, matching
from ..session import session_id
from .matches import all_founders, require_facts

router = APIRouter(prefix="/emails", tags=["emails"])

_KIND_TEXT = {
    "number": "number not found in your profile or the founder's data",
    "skill": "skill not in your profile",
    "city": "city not in your profile or the founder's data",
    "name": "name not found in your profile or the founder's data",
    "url": "link not in your profile or the startup's data",
    "cgpa": "grades (CGPA/GPA) are never included",
    "phone": "phone numbers are never included",
    "product_claim": "claims to have used their product",
    "cliche": "flattery cliché",
    "time": "time word with no dated fact behind it",
}


def _reasons(facts: ProfileFacts, db: Session) -> dict[int, list[matching.Reason]]:
    """Reasons for every founder, from one ranking (TF-IDF is fitted over all startups)."""
    return {m.founder.id: m.reasons for m in matching.rank_founders(facts, all_founders(db))}


def _claims(draft: email_gen.Draft) -> list[ClaimOut]:
    return [ClaimOut(**vars(c)) for c in draft.claims]


def _facts_used(draft: email_gen.Draft) -> list[FactUsedOut]:
    return [FactUsedOut(**vars(f)) for f in draft.facts_used]


def _unsupported(v: email_gen.Verification) -> list[UnsupportedOut]:
    return [UnsupportedOut(**vars(u)) for u in v.unsupported]


def intended_recipient(founder: Founder) -> str:
    address = founder.email or "no address on record"
    return f"{address} ({founder.email_status}, confidence {founder.email_confidence:.2f})"


def own_outreach(db: Session, outreach_id: int, sid: str) -> Outreach:
    """An outreach row of this session; other sessions' rows look like they do not exist."""
    outreach = db.get(Outreach, outreach_id)
    if outreach is None or outreach.session_id != sid:
        raise HTTPException(status_code=404, detail="Outreach not found")
    return outreach


@router.post("/generate", response_model=list[EmailDraftOut])
def generate_emails(
    body: EmailGenerateIn, db: Session = Depends(get_db), sid: str = Depends(session_id)
) -> list[EmailDraftOut]:
    facts = require_facts(db, sid)
    ids = list(dict.fromkeys(body.founder_ids))
    founders = {f.id: f for f in db.scalars(select(Founder).where(Founder.id.in_(ids)))}
    missing = [i for i in ids if i not in founders]
    if missing:
        raise HTTPException(status_code=404, detail=f"Founder(s) not found: {missing}")
    reasons = _reasons(facts, db)

    out: list[EmailDraftOut] = []
    for fid in ids:
        founder = founders[fid]
        try:
            draft = email_gen.generate(facts, founder, reasons.get(fid, []))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        # Regenerating replaces an unsent draft instead of piling up copies.
        outreach = db.scalars(
            select(Outreach)
            .where(Outreach.session_id == sid, Outreach.founder_id == fid, Outreach.status == "drafted")
            .order_by(Outreach.id)
        ).first()
        if outreach is None:
            outreach = Outreach(founder_id=fid, session_id=sid, status="drafted")
            db.add(outreach)
        outreach.email_subject = draft.subject
        outreach.email_body = draft.body
        db.flush()
        out.append(EmailDraftOut(
            outreach_id=outreach.id,
            founder_id=fid,
            email_subject=draft.subject,
            email_body=draft.body,
            word_count=draft.word_count,
            claims=_claims(draft),
            facts_used=_facts_used(draft),
            faithful=draft.verification.faithful,
            unsupported=_unsupported(draft.verification),
            to_email=founder.email,
            email_status=founder.email_status,
            email_confidence=founder.email_confidence,
        ))
    db.commit()
    return out


@router.post("/check", response_model=EmailCheckOut)
def check_email(body: EmailCheckIn, db: Session = Depends(get_db), sid: str = Depends(session_id)) -> EmailCheckOut:
    """Verify user-edited text. Warns only: nothing is blocked or changed."""
    facts = require_facts(db, sid)
    founder = db.get(Founder, body.founder_id)
    if founder is None:
        raise HTTPException(status_code=404, detail="Founder not found")
    result = email_gen.check(body.text, facts, founder)
    warnings = [f'"{u.text}": {_KIND_TEXT[u.kind]}' for u in result.unsupported]
    count = email_gen.word_count(body.text)
    if not email_gen.WORD_MIN <= count <= email_gen.WORD_MAX:
        warnings.append(f"{count} words; aim for {email_gen.WORD_MIN}-{email_gen.WORD_MAX}")
    return EmailCheckOut(
        faithful=result.faithful, unsupported=_unsupported(result), warnings=warnings, word_count=count
    )


@router.post("/followup", response_model=FollowupOut)
def draft_followup(body: FollowupIn, db: Session = Depends(get_db), sid: str = Depends(session_id)) -> FollowupOut:
    facts = require_facts(db, sid)
    outreach = own_outreach(db, body.outreach_id, sid)
    reasons = _reasons(facts, db).get(outreach.founder_id, [])
    try:
        draft = email_gen.generate_followup(facts, outreach.founder, reasons, outreach.email_subject or "Internship")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    outreach.followup_subject = draft.subject
    outreach.followup_body = draft.body
    db.commit()
    return FollowupOut(
        outreach_id=outreach.id,
        founder_id=outreach.founder_id,
        followup_subject=draft.subject,
        followup_body=draft.body,
        claims=_claims(draft),
        facts_used=_facts_used(draft),
        faithful=draft.verification.faithful,
        unsupported=_unsupported(draft.verification),
        follow_up_due=outreach.follow_up_due,
    )


@router.post("/test-send", response_model=EmailTestSendOut)
def test_send(body: EmailTestSendIn, db: Session = Depends(get_db), sid: str = Depends(session_id)) -> EmailTestSendOut:
    """Send a draft to MY_EMAIL from .env. The recipient is never taken from the request or the founder."""
    s = get_settings()
    if not (s.smtp_host and s.my_email):
        raise HTTPException(status_code=503, detail="SMTP not configured: set SMTP_HOST and MY_EMAIL in .env")

    outreach = own_outreach(db, body.outreach_id, sid)
    intended = intended_recipient(outreach.founder)

    msg = EmailMessage()
    msg["From"] = s.smtp_from or s.smtp_user or s.my_email
    msg["To"] = s.my_email
    msg["Subject"] = f"[TEST] {outreach.email_subject}"
    msg.set_content(f"{outreach.email_body}\n\n--\nIntended recipient: {intended}")

    try:
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            if s.smtp_use_tls:
                smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        raise HTTPException(status_code=502, detail=f"SMTP error: {exc}") from exc

    outreach.status = "test_sent"
    db.commit()
    return EmailTestSendOut(outreach_id=outreach.id, sent_to=s.my_email, status="test_sent", intended_recipient=intended)
