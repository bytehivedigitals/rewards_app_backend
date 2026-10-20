"""Email service — SMTP (Gmail) sender with branded HTML templates.

Modeled after app/utils/storage.py: graceful degradation when SMTP is not
configured (logs a warning instead of crashing the request).

Sending is synchronous (smtplib) — always call it from FastAPI BackgroundTasks
or asyncio.to_thread so request handlers are never blocked.
"""

import asyncio
import smtplib
import logging
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("upahaar.email")

BRAND = settings.EMAIL_FROM_NAME
PRIMARY = "#4f46e5"      # indigo
DARK = "#111827"
MUTED = "#6b7280"
BG = "#f3f4f6"


def is_smtp_configured() -> bool:
    """Check if SMTP credentials are present."""
    return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD)


# ── HTML template ────────────────────────────────────────────────────

def render_email(title: str, heading: str, body_html: str,
                 cta_label: str = None, cta_href: str = None) -> str:
    """Render a branded HTML email."""
    cta = ""
    if cta_label and cta_href:
        cta = (
            f'<a href="{cta_href}" style="display:inline-block;margin:24px 0;padding:12px 28px;'
            f'background:{PRIMARY};color:#ffffff;text-decoration:none;border-radius:8px;'
            f'font-weight:600;">{cta_label}</a>'
        )
    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:{BG};font-family:Helvetica,Arial,sans-serif;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{BG};padding:32px 0;">
    <tr><td align="center">
      <table role="presentation" width="560" cellpadding="0" cellspacing="0"
             style="background:#ffffff;border-radius:12px;overflow:hidden;
                    box-shadow:0 1px 3px rgba(0,0,0,0.08);">
        <tr>
          <td style="background:{PRIMARY};padding:24px 32px;">
            <div style="font-size:20px;font-weight:700;color:#ffffff;">{BRAND}</div>
          </td>
        </tr>
        <tr><td style="padding:32px;">
          <h1 style="margin:0 0 16px;font-size:22px;color:{DARK};">{heading}</h1>
          <div style="font-size:15px;line-height:1.6;color:{DARK};">{body_html}</div>
          {cta}
          <p style="margin-top:32px;font-size:12px;color:{MUTED};">
            This is an automated message from {BRAND}. Please do not reply to this email.
          </p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body>
</html>"""


# ── Email builders ───────────────────────────────────────────────────

def welcome_email(name: str, referral_code: str) -> tuple[str, str]:
    """(subject, html) for a new signup."""
    subject = f"Welcome to {BRAND}! 🎉"
    body = (
        f"<p>Hi <strong>{name}</strong>,</p>"
        f"<p>Welcome to <strong>{BRAND}</strong>! We're thrilled to have you on board.</p>"
        f"<p>Your account is ready. Start earning reward points by uploading your "
        f"purchase bills — every ₹100 spent earns you points you can redeem for "
        f"exciting products.</p>"
        f"<p>Your referral code: <strong style=\"color:{PRIMARY};font-size:18px;\">{referral_code}</strong> "
        f"— share it with your business friends and grow your rewards!</p>"
    )
    return subject, render_email(subject, "Welcome aboard! 🎉", body,
                                 cta_label="Open App", cta_href="https://upahaar.app")


def welcome_back_email(name: str, points_balance: int) -> tuple[str, str]:
    """(subject, html) for a returning user login."""
    subject = f"Welcome back, {name}! 👋"
    body = (
        f"<p>Hi <strong>{name}</strong>,</p>"
        f"<p>Good to see you again! Here's your current wallet summary:</p>"
        f"<p style=\"font-size:28px;font-weight:700;color:{PRIMARY};\">{points_balance:,} points</p>"
        f"<p>Keep uploading bills to grow your balance and check the catalog for "
        f"the latest rewards.</p>"
    )
    return subject, render_email(subject, "Welcome back! 👋", body,
                                 cta_label="View Wallet", cta_href="https://upahaar.app")


def points_credited_email(name: str, points: int, new_balance: int,
                          reason: str) -> tuple[str, str]:
    """(subject, html) when points are credited (bill approval, admin adjustment)."""
    subject = f"+{points} points credited to your wallet"
    body = (
        f"<p>Hi <strong>{name}</strong>,</p>"
        f"<p>Great news — <strong>{points} points</strong> have been credited to your {BRAND} wallet.</p>"
        f"<p style=\"background:{BG};padding:16px;border-radius:8px;\">\n"
        f"  <strong>Reason:</strong> {reason}<br>\n"
        f"  <strong>New balance:</strong> <span style=\"color:{PRIMARY};font-weight:700;\">{new_balance:,} points</span>\n"
        f"</p>"
        f"<p>Redeem your points for exciting products in the app catalog.</p>"
    )
    return subject, render_email(subject, f"+{points} points credited", body,
                                 cta_label="Redeem Now", cta_href="https://upahaar.app")


def redemption_email(name: str, product_name: str, quantity: int,
                     points_used: int, new_balance: int,
                     estimated_delivery: str) -> tuple[str, str]:
    """(subject, html) for a successful redemption order."""
    subject = f"Redemption confirmed — {product_name}"
    body = (
        f"<p>Hi <strong>{name}</strong>,</p>"
        f"<p>Your redemption order has been placed successfully! 🎁</p>"
        f"<p style=\"background:{BG};padding:16px;border-radius:8px;\">\n"
        f"  <strong>Product:</strong> {product_name} × {quantity}<br>\n"
        f"  <strong>Points used:</strong> {points_used:,}<br>\n"
        f"  <strong>Remaining balance:</strong> {new_balance:,} points<br>\n"
        f"  <strong>Estimated delivery:</strong> {estimated_delivery}\n"
        f"</p>"
        f"<p>We'll notify you when your order is confirmed and shipped.</p>"
    )
    return subject, render_email(subject, "Redemption confirmed 🎁", body,
                                 cta_label="Track Order", cta_href="https://upahaar.app")


def redemption_cancelled_email(name: str, product_name: str,
                               points_refunded: int) -> tuple[str, str]:
    """(subject, html) when a redemption is cancelled and points refunded."""
    subject = f"Redemption cancelled — {points_refunded} points refunded"
    body = (
        f"<p>Hi <strong>{name}</strong>,</p>"
        f"<p>Your order for <strong>{product_name}</strong> has been cancelled and "
        f"<strong>{points_refunded} points</strong> have been refunded to your wallet.</p>"
    )
    return subject, render_email(subject, "Order cancelled", body)


# ── Sender ───────────────────────────────────────────────────────────

def send_email(to: str, subject: str, html: str, text: str = None) -> bool:
    """Send an email over SMTP. Returns True on success, False on failure.

    Never raises — callers (background tasks) should log-and-continue.
    """
    if not to:
        logger.info("[EMAIL] Skipped — no recipient for '%s'", subject)
        return False

    if not settings.EMAILS_ENABLED:
        logger.info("[EMAIL] Disabled via EMAILS_ENABLED=false — skipped '%s'", subject)
        return False

    if not is_smtp_configured():
        logger.warning(
            "[EMAIL] SMTP not configured (SMTP_PASSWORD missing) — skipped '%s' to %s. "
            "Set SMTP_PASSWORD (Gmail App Password) in .env.", subject, to
        )
        return False

    msg = EmailMessage()
    msg["From"] = f"{settings.EMAIL_FROM_NAME} <{settings.EMAIL_FROM}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text or subject)
    msg.add_alternative(html, subtype="html")

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("[EMAIL] Sent '%s' to %s", subject, to)
        return True
    except Exception as exc:
        logger.error("[EMAIL] Failed to send '%s' to %s: %s", subject, to, exc)
        return False


async def send_email_async(to: str, subject: str, html: str, text: str = None) -> bool:
    """Async wrapper — runs the blocking SMTP call in a worker thread."""
    return await asyncio.to_thread(send_email, to, subject, html, text)


def send_admin_email(subject: str, html: str, text: str = None) -> bool:
    """Send an email to the configured admin notify address."""
    return send_email(settings.ADMIN_NOTIFY_EMAIL, subject, html, text)


async def send_admin_email_async(subject: str, html: str, text: str = None) -> bool:
    return await asyncio.to_thread(send_admin_email, subject, html, text)
