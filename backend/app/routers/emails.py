import smtplib
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..models import Founder, Outreach
from ..schemas import EmailDraftOut, EmailGenerateIn, EmailTestSendIn, EmailTestSendOut

router = APIRouter(prefix="/emails", tags=["emails"])


@router.post("/generate", response_model=EmailDraftOut)
def generate_email(body: EmailGenerateIn, db: Session = Depends(get_db)) -> EmailDraftOut:
    founder = db.get(Founder, body.founder_id)
    if founder is None:
        raise HTTPException(status_code=404, detail="Founder not found")

    # Stub: plain template. Personalisation from profile/founder overlap comes later.
    first_name = founder.name.split()[0] if founder.name else "there"
    subject = f"Quick hello re: {founder.startup.name}"
    body_text = (
        f"Hi {first_name},\n\n"
        f"I came across {founder.startup.name} and would love to learn more about what you're building.\n\n"
        "Best regards"
    )
    outreach = Outreach(founder_id=founder.id, email_subject=subject, email_body=body_text, status="drafted")
    db.add(outreach)
    db.commit()
    db.refresh(outreach)
    return EmailDraftOut(
        outreach_id=outreach.id,
        founder_id=founder.id,
        email_subject=outreach.email_subject,
        email_body=outreach.email_body,
    )


@router.post("/test-send", response_model=EmailTestSendOut)
def test_send(body: EmailTestSendIn, db: Session = Depends(get_db)) -> EmailTestSendOut:
    """Send a draft to MY_EMAIL from .env. The recipient is never taken from the request."""
    s = get_settings()
    if not (s.smtp_host and s.my_email):
        raise HTTPException(status_code=503, detail="SMTP_HOST and MY_EMAIL must be set in .env")

    outreach = db.get(Outreach, body.outreach_id)
    if outreach is None:
        raise HTTPException(status_code=404, detail="Outreach draft not found")

    msg = EmailMessage()
    msg["From"] = s.smtp_from or s.smtp_user or s.my_email
    msg["To"] = s.my_email
    msg["Subject"] = f"[TEST] {outreach.email_subject}"
    msg.set_content(outreach.email_body)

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
    return EmailTestSendOut(outreach_id=outreach.id, sent_to=s.my_email, status="test_sent")
