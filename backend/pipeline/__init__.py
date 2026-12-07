"""Offline email-discovery pipeline. Run with: python -m pipeline.run_emails

Hard rules enforced in code:
- never sends an email (the SMTP check stops at RCPT TO and never issues DATA)
- never contacts LinkedIn, GitHub or any third-party API; only the startup's own domain
- obeys robots.txt and a per-domain rate limit
"""
