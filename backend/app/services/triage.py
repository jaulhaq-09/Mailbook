"""Universal 3-Tier Hybrid Email Intelligence Funnel with Grounded Provenance Proofs:

Tier 1: Deterministic rules, List-Unsubscribe, noreply, marketing promos, receipts & VIP rules (<1ms, $0)
Tier 2: Local NLP + Strict Date/Deadline Extraction + URL-stripped Summaries + PDF X-Ray ($0)
Tier 3: Gemini API semantic summarization, grounded proof, reply drafting & Q&A (respects strict_local_privacy)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from dateutil import parser as dateutil_parser

from app.config import Settings

log = logging.getLogger("mailbook.triage")

NOISE_DOMAINS = (
    "linkedin.com",
    "quora.com",
    "medium.com",
    "substack.com",
    "mailchimp.com",
    "sendgrid.net",
    "coursera.org",
    "udemy.com",
    "swiggy.in",
    "zomato.com",
    "myntra.com",
    "flipkart.com",
    "amazon.in",
    "unloxacademy.com",
    "internshala.com",
    "unstop.com",
    "promotions.",
    "marketing.",
)

NOISE_KEYWORDS = (
    "unsubscribe",
    "opt out",
    "manage preferences",
    "promotional",
    "flash sale",
    "limited time offer",
    "limited seats",
    "% off",
    "coupon",
    "weekly digest",
    "daily digest",
    "weekly roundup",
    "people also viewed",
    "jobs you might like",
    "webinar invite",
    "newsletter",
    "quarterly reminder",
    "terms of service",
    "privacy policy",
    "community guidelines",
    "training program",
    "greetings from",
    "warm greetings",
    "we are pleased to inform you about",
    "enroll now",
    "register now",
    "applicable program fees",
    "program fee",
    "registration fee",
    "training fee",
    "career development program",
    "career development opportunity",
    "gain industry-relevant training",
    "internship exposure",
    "placement assistance",
    "book your seat",
    "certificate of completion",
)

PROMO_COMMERCIAL_PHRASES = (
    "applicable program fees",
    "program fee",
    "registration fee",
    "training fee",
    "career development program",
    "career development opportunity",
    "gain industry-relevant training",
    "internship exposure",
    "placement assistance",
    "warm greetings",
    "greetings from *team",
    "book your seat",
    "limited seats",
    "hurry up",
)

STATUS_ONLY_NOTICE_RE = re.compile(
    r"\b(?:was|has been|is)\s+(?:approved|rejected|accepted|submitted|recorded|completed|closed)\b",
    re.IGNORECASE,
)

RECEIPT_BILL_KEYWORDS = (
    "invoice",
    "receipt",
    "payment successful",
    "payment received",
    "order confirmed",
    "transaction id",
    "booking confirmation",
    "pnr",
    "debited",
    "statement",
    "tax invoice",
    "subscription renewed",
)

UPDATE_KEYWORDS = (
    "shipped",
    "out for delivery",
    "delivered",
    "pull request",
    "commit",
    "build failed",
    "build succeeded",
    "calendar invitation",
    "event reminder",
    "password changed",
    "new sign-in",
    "purchase verification",
)

URGENT_KEYWORDS = (
    "urgent",
    "action required",
    "immediate",
    "last date",
    "final reminder",
    "due today",
    "due tomorrow",
    "expires today",
    "mandatory",
    "shortlisted",
    "interview scheduled",
    "offer letter",
    "otp",
    "verification code",
    "security alert",
    "approval required",
    "overdue",
    "new assignment",
)

# Strict temporal patterns: ONLY match genuine dates, days, or relative days (never generic nouns)
MONTH_NAMES = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DAY_NAMES = r"(?:today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
TIME_OPT = r"(?:\s*(?:at|,)?\s*\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm))?"

DEADLINE_PATTERNS = [
    # e.g. "22 Dec 2026, 9:30 AM" or "22nd December 2026"
    re.compile(rf"\b(\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH_NAMES}(?:\s+\d{{2,4}})?{TIME_OPT})\b", re.IGNORECASE),
    # e.g. "Dec 22, 2026" or "December 22"
    re.compile(rf"\b({MONTH_NAMES}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,\s*\d{{2,4}})?{TIME_OPT})\b", re.IGNORECASE),
    # e.g. "28/12/2026" or "2026-12-28"
    re.compile(r"\b(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}|\d{4}-\d{2}-\d{2})\b"),
    # e.g. "due tomorrow", "by Friday 5 PM", "deadline: today"
    re.compile(rf"\b(?:due|by|before|deadline|on)\s*:?\s*({DAY_NAMES}{TIME_OPT})\b", re.IGNORECASE),
]

QUESTION_OR_REQUEST = re.compile(
    r"(\bplease\b|\bcould you\b|\bcan you\b|\bkindly\b|\blet me know\b|\bconfirm\b|\bsend me\b|\breply\b|\bapprove\b|\bfollow up\b|\?)",
    re.IGNORECASE,
)

URL_RE = re.compile(r"<?https?://\S+>?", re.IGNORECASE)
MARKDOWN_NOISE_RE = re.compile(r"[*_`~]+")
BOILERPLATE_STARTS = (
    "unsubscribe",
    "view in browser",
    "sent from my",
    "you received this message because",
    "to unsubscribe",
    "if you are unable to view",
    "copyright",
    "all rights reserved",
    "google llc",
    "youtube",
    "posted a new",
)


@dataclass
class TriageResult:
    priority_score: int
    bucket: str  # urgent | people | documents | updates | noise
    tldr_bullets: list[str]
    deadlines: list[dict[str, str]]
    action_required: str
    proof_quote: str
    proof_source: str
    suggested_reply: str
    classified_by: str


def _clean_text_line(raw: str) -> str:
    no_urls = URL_RE.sub("", raw)
    no_md = MARKDOWN_NOISE_RE.sub("", no_urls)
    clean = " ".join(no_md.split()).strip(" .,-:;|>")
    return clean


WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def parse_deadline_datetime(when_str: str, reference_dt: datetime | None = None) -> datetime | None:
    """Convert extracted date/time phrases into a UTC datetime for live countdown timers."""
    raw = (when_str or "").strip()
    if not raw:
        return None
    ref = reference_dt or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    low = raw.lower()

    # Check if an explicit time (e.g. 5 PM, 14:30) was mentioned; otherwise default to 17:00 or 23:59
    has_time = bool(re.search(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b", low))
    default_base = ref.replace(hour=23, minute=59, second=0, microsecond=0)

    def _apply_time(base_dt: datetime) -> datetime:
        if not has_time:
            return base_dt.replace(hour=23, minute=59, second=0, microsecond=0)
        try:
            t_only = dateutil_parser.parse(raw, default=base_dt, fuzzy=True)
            return base_dt.replace(hour=t_only.hour, minute=t_only.minute, second=0, microsecond=0)
        except Exception:
            return base_dt

    if "today" in low or "tonight" in low:
        return _apply_time(default_base).astimezone(timezone.utc)
    if "tomorrow" in low:
        return _apply_time(default_base + timedelta(days=1)).astimezone(timezone.utc)

    for idx, wd in enumerate(WEEKDAYS):
        if wd in low:
            days_ahead = (idx - ref.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            return _apply_time(default_base + timedelta(days=days_ahead)).astimezone(timezone.utc)

    try:
        dayfirst = bool(re.match(r"^\d{1,2}[/\-]\d{1,2}", raw))
        parsed = dateutil_parser.parse(raw, default=default_base, fuzzy=True, dayfirst=dayfirst)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ref.tzinfo)
        # If no explicit year in string and date landed far in past (>45d before ref), assume next year
        if not re.search(r"\b20\d{2}\b", raw) and (ref - parsed).days > 45:
            parsed = parsed.replace(year=parsed.year + 1)
        return parsed.astimezone(timezone.utc)
    except Exception:
        return None


def _scan_lines_for_deadlines(
    text: str, source_label: str, reference_dt: datetime | None = None
) -> list[dict[str, str]]:
    seen: set[str] = set()
    found: list[dict[str, str]] = []
    ref = reference_dt or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)

    for line in text.splitlines():
        clean = _clean_text_line(line)
        if not clean or len(clean) > 260:
            continue
        low = clean.lower()
        if any(low.startswith(b) for b in BOILERPLATE_STARTS):
            continue
        # Ignore past status alerts (e.g. 'Your event "..." was approved') unless explicitly a deadline
        if STATUS_ONLY_NOTICE_RE.search(clean) and not any(
            k in low for k in ("due ", "deadline", "last date", "submit before")
        ):
            continue
        # Strip quoted titles and ' - YYYY-MM-DD' title suffixes so historical event names aren't treated as due dates
        scannable = re.sub(r'["\u201c][^"\u201d\n]{3,140}["\u201d]', '""', clean)
        scannable = re.sub(r"\s+-\s+\d{4}-\d{2}-\d{2}\b", "", scannable)
        for pat in DEADLINE_PATTERNS:
            m = pat.search(scannable)
            if m:
                when = m.group(1).strip(" .,-:;)")
                if len(when) < 3 or when.lower() in seen:
                    continue
                seen.add(when.lower())
                dt = parse_deadline_datetime(when, reference_dt=ref)
                # Ignore stale historical dates from >3 days before the email itself was received
                if dt is not None and (ref - dt).total_seconds() > 3 * 86400:
                    continue
                item: dict[str, str] = {"when": when[:60], "context": clean[:200], "source": source_label}
                if dt is not None:
                    item["due_at"] = dt.isoformat()
                found.append(item)
                break
        if len(found) >= 3:
            break
    return found


def _extract_deadlines_with_proof(
    subject: str,
    body_text: str,
    attachment_text: str,
    attachment_names: list[str],
    reference_dt: datetime | None = None,
) -> tuple[list[dict[str, str]], str, str]:
    subj_deadlines = _scan_lines_for_deadlines(subject, "Subject", reference_dt=reference_dt)
    body_deadlines = _scan_lines_for_deadlines(body_text, "Email Body", reference_dt=reference_dt)
    att_label = f"Attachment: {attachment_names[0]}" if attachment_names else "PDF Attachment"
    att_deadlines = (
        _scan_lines_for_deadlines(attachment_text, att_label, reference_dt=reference_dt) if attachment_text else []
    )

    combined = (att_deadlines + body_deadlines + subj_deadlines)[:3]
    if combined:
        first = combined[0]
        return combined, first["context"][:240], first["source"][:160]

    for line in body_text.splitlines():
        clean = _clean_text_line(line)
        if 20 <= len(clean) <= 220 and QUESTION_OR_REQUEST.search(clean):
            if not any(b in clean.lower() for b in BOILERPLATE_STARTS):
                return [], clean[:240], "Email Body"

    if attachment_text.strip():
        first_att = _clean_text_line(" ".join(attachment_text.splitlines()[:2]))[:220]
        if first_att:
            return [], first_att, att_label

    return [], "", ""


def _local_bullets(subject: str, body: str, attachment_text: str, deadlines: list[dict[str, str]]) -> list[str]:
    combined = f"{body}\n{attachment_text}".strip()
    raw_chunks = re.split(r"(?<=[.!?])\s+|\n+", combined)
    bullets: list[str] = []
    for chunk in raw_chunks:
        s = _clean_text_line(chunk)
        if len(s) < 20:
            continue
        low = s.lower()
        if any(skip in low for skip in BOILERPLATE_STARTS):
            continue
        if s.startswith("[") and s.endswith("]"):
            continue
        # Skip email-only greetings
        if re.match(r"^(hi|hello|dear|greetings)\b[^.!?]{0,35}$", low):
            continue
        bullets.append(s[:160] + ("..." if len(s) > 160 else ""))
        if len(bullets) >= 2:
            break
    if deadlines:
        bullets.append(f"Date noted ({deadlines[0]['source']}): {deadlines[0]['when']}")
    if not bullets:
        bullets.append(_clean_text_line(subject) or "Email received.")
    return bullets[:3]


def _default_reply(sender_name: str, subject: str, action_required: str, tone: str = "formal") -> str:
    greeting = f"Dear {sender_name}," if sender_name else "Hello,"
    if tone == "followup":
        return (
            f"Hi {sender_name or 'there'},\n\n"
            f"Following up briefly on my previous note regarding \"{subject}\". "
            "Could you please share an update when you have a moment?\n\nBest regards"
        )
    if tone == "brief":
        return f"Hi {sender_name or 'there'},\n\nReceived, thank you! I will handle this.\n\nBest regards"
    if tone == "decline":
        return (
            f"{greeting}\n\nThank you for reaching out regarding \"{subject}\". "
            "Unfortunately, I won't be able to proceed at this time.\n\nBest regards"
        )
    if tone == "friendly":
        return (
            f"Hi {sender_name or 'there'},\n\nThanks for reaching out about \"{subject}\"! "
            f"{'I have noted the deadline and will follow up shortly.' if action_required else 'Got it, appreciate the update.'}\n\nBest"
        )
    return (
        f"{greeting}\n\nThank you for your email regarding \"{subject}\". "
        f"{'I have noted the details and will complete this promptly.' if action_required else 'I acknowledge receipt and will follow up as needed.'}\n\nBest regards"
    )


def tier1_and_tier2_triage(
    *,
    sender_name: str,
    sender_email: str,
    subject: str,
    body_text: str,
    attachment_text: str,
    attachment_names: list[str],
    headers: dict[str, str],
    vip_rules: list[dict[str, str]],
    reference_dt: datetime | None = None,
) -> tuple[TriageResult, bool]:
    """Run Tier 1 (rules/headers) + Tier 2 (local NLP/regex/PDF). Returns (result, should_escalate)."""
    sender_low = sender_email.lower()
    text_all = f"{subject}\n{body_text}\n{attachment_text}".strip()
    low_all = text_all.lower()
    subj_low = subject.lower()

    # Check user VIP / Mute rules first
    for rule in vip_rules:
        pat = rule["match_pattern"].lower()
        if pat in sender_low or pat in sender_name.lower() or pat in subj_low:
            if rule["rule_type"] == "always_mute":
                return (
                    TriageResult(
                        priority_score=1,
                        bucket="noise",
                        tldr_bullets=[f"Muted by your rule matching '{rule['match_pattern']}'."],
                        deadlines=[],
                        action_required="",
                        proof_quote="",
                        proof_source="",
                        suggested_reply="",
                        classified_by="rules",
                    ),
                    False,
                )
            if rule["rule_type"] == "always_urgent":
                deadlines, quote, src = _extract_deadlines_with_proof(
                    subject, body_text, attachment_text, attachment_names, reference_dt=reference_dt
                )
                bullets = _local_bullets(subject, body_text, attachment_text, deadlines)
                return (
                    TriageResult(
                        priority_score=10,
                        bucket="urgent",
                        tldr_bullets=bullets,
                        deadlines=deadlines,
                        action_required=f"Priority message from {sender_name or sender_email}",
                        proof_quote=quote,
                        proof_source=src or "VIP Sender Rule",
                        suggested_reply=_default_reply(sender_name, subject, "VIP reply"),
                        classified_by="rules",
                    ),
                    True,
                )

    has_unsub = bool(headers.get("list-unsubscribe")) or "unsubscribe" in low_all[-1500:]
    is_bulk = headers.get("precedence", "").lower() in ("bulk", "list", "junk")
    is_noreply = any(
        tok in sender_low for tok in ("noreply", "no-reply", "donotreply", "newsletter", "notifications@", "mailer@")
    )

    deadlines, proof_quote, proof_source = _extract_deadlines_with_proof(
        subject, body_text, attachment_text, attachment_names, reference_dt=reference_dt
    )
    is_urgent_kw = any(k in low_all for k in URGENT_KEYWORDS)
    is_receipt_doc = any(k in low_all for k in RECEIPT_BILL_KEYWORDS) or bool(attachment_names)
    is_update = any(k in low_all for k in UPDATE_KEYWORDS)
    is_noise_domain = any(d in sender_low for d in NOISE_DOMAINS)
    is_noise_kw = any(k in low_all for k in NOISE_KEYWORDS)
    is_paid_promo = any(p in low_all for p in PROMO_COMMERCIAL_PHRASES)
    asks_question = bool(QUESTION_OR_REQUEST.search(body_text[:1500]))

    # Tier 1: Marketing promos, paid training blasts, legal ToS reminders, newsletters & bulk mail
    if is_paid_promo or is_noise_domain or (has_unsub and is_noise_kw) or (is_bulk and is_noreply) or (is_noise_kw and not attachment_names):
        is_genuine_offer = (
            not is_paid_promo
            and ("otp" in low_all or "verification code" in low_all or "shortlisted" in low_all or "offer letter" in low_all)
        )
        if not is_genuine_offer:
            return (
                TriageResult(
                    priority_score=2,
                    bucket="noise",
                    tldr_bullets=_local_bullets(subject, body_text, "", [])[:1],
                    deadlines=[],
                    action_required="",
                    proof_quote="",
                    proof_source="",
                    suggested_reply="",
                    classified_by="rules",
                ),
                False,
            )

    # Tier 1: Informational system updates (Terms of Service, shipping, build or event approval alerts)
    is_status_alert = bool(STATUS_ONLY_NOTICE_RE.search(low_all)) and not any(
        k in low_all for k in ("submit before", "last date", "due before", "due by", "due tomorrow", "due today")
    )
    if (
        (is_update and is_noreply)
        or is_status_alert
        or "terms of service" in low_all
        or "purchase verification" in low_all
    ):
        return (
            TriageResult(
                priority_score=4,
                bucket="updates",
                tldr_bullets=_local_bullets(subject, body_text, attachment_text, []),
                deadlines=[],
                action_required="",
                proof_quote="",
                proof_source="",
                suggested_reply="",
                classified_by="rules",
            ),
            False,
        )

    # Tier 2: Documents, Real Deadlines & Human Conversations
    score = 5
    bucket = "people"
    action = ""

    if is_receipt_doc:
        bucket = "documents"
        score = 6
    if is_urgent_kw or deadlines:
        if "otp" in low_all or "verification code" in low_all or "security alert" in low_all:
            bucket = "urgent"
            score = 9
        elif deadlines or is_urgent_kw:
            bucket = "urgent"
            score = 8 if not is_urgent_kw else 9
    elif not is_noreply and asks_question and bucket == "people":
        score = 7
    elif is_noreply and bucket == "people":
        bucket = "updates"
        score = 4

    clean_subj = _clean_text_line(subject)[:70]
    if deadlines:
        action = f"{clean_subj} (Due {deadlines[0]['when']})"
    elif bucket == "urgent":
        action = clean_subj
    elif asks_question and not is_noreply:
        action = f"Reply to {sender_name or sender_email}"

    bullets = _local_bullets(subject, body_text, attachment_text, deadlines)
    reply = _default_reply(sender_name, subject, action) if not is_noreply else ""

    should_escalate = score >= 7 or bool(attachment_text) or (not is_noreply and len(body_text) > 160)
    return (
        TriageResult(
            priority_score=score,
            bucket=bucket,
            tldr_bullets=bullets,
            deadlines=deadlines,
            action_required=action[:180],
            proof_quote=proof_quote,
            proof_source=proof_source,
            suggested_reply=reply,
            classified_by="nlp",
        ),
        should_escalate,
    )


class TriageService:
    """Orchestrates the 3-Tier Funnel and on-demand AI features (Draft Reply, Ask Inbox)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._key_rejected = False

    @property
    def ai_enabled(self) -> bool:
        if self._key_rejected:
            return False
        key = (self.settings.gemini_api_key or "").strip()
        return bool(key) and not key.startswith("your-")

    async def analyze_email(
        self,
        *,
        sender_name: str,
        sender_email: str,
        subject: str,
        body_text: str,
        attachment_text: str,
        attachment_names: list[str],
        headers: dict[str, str],
        vip_rules: list[dict[str, str]],
        reference_dt: datetime | None = None,
        allow_ai: bool = True,
        force_ai: bool = False,
    ) -> TriageResult:
        baseline, should_escalate = tier1_and_tier2_triage(
            sender_name=sender_name,
            sender_email=sender_email,
            subject=subject,
            body_text=body_text,
            attachment_text=attachment_text,
            attachment_names=attachment_names,
            headers=headers,
            vip_rules=vip_rules,
            reference_dt=reference_dt,
        )

        if not allow_ai or not self.ai_enabled or (not should_escalate and not force_ai):
            return baseline

        try:
            ai_res = await self._call_gemini_triage(
                sender_name=sender_name,
                sender_email=sender_email,
                subject=subject,
                body_text=body_text,
                attachment_text=attachment_text,
                fallback_quote=baseline.proof_quote,
                fallback_source=baseline.proof_source,
            )
            if ai_res:
                return ai_res
        except Exception as exc:
            log.warning("Gemini triage fallback triggered: %s", exc)
        return baseline

    async def _call_gemini_triage(
        self,
        *,
        sender_name: str,
        sender_email: str,
        subject: str,
        body_text: str,
        attachment_text: str,
        fallback_quote: str,
        fallback_source: str,
    ) -> TriageResult | None:
        prompt = f"""You are an intelligent email assistant for a real-world user.
Analyze this email and any extracted PDF attachment text, and respond with ONLY valid JSON:
{{
  "priority_score": <integer 1-10 where 9-10 is urgent deadline/OTP/reply today, 6-8 is important person/document, 3-5 is normal update, 1-2 is newsletter/promo noise>,
  "bucket": <one of "urgent", "people", "documents", "updates", "noise">,
  "tldr_bullets": [<2 or 3 crisp factual bullets without URLs>],
  "deadlines": [{{"when": "<exact date/time string>", "context": "<exact short quote>", "source": "<Email Body or Attachment name>"}}],
  "action_required": "<short action phrase or empty string>",
  "proof_quote": "<verbatim sentence from email or PDF proving the deadline/action, else empty>",
  "proof_source": "<Email Body or Attachment: filename.pdf>",
  "suggested_reply": "<polite ready-to-send reply if reply makes sense, else empty string>"
}}

Sender: {sender_name} <{sender_email}>
Subject: {subject}
Body:
{body_text[:3500]}

Attachment Text:
{attachment_text[:2500]}
"""
        raw = await self._gemini_generate(prompt, json_mode=True)
        if not raw:
            return None
        data = json.loads(raw)
        bucket = data.get("bucket", "people")
        if bucket not in ("urgent", "people", "documents", "updates", "noise"):
            bucket = "people"
        score = max(1, min(10, int(data.get("priority_score", 5))))
        bullets = [str(b) for b in (data.get("tldr_bullets") or [])][:3]
        deadlines = []
        for d in (data.get("deadlines") or [])[:3]:
            if d.get("when"):
                when_txt = str(d["when"])
                dt = parse_deadline_datetime(when_txt, reference_dt=None)
                item = {
                    "when": when_txt,
                    "context": str(d.get("context", "")),
                    "source": str(d.get("source", "Email Body")),
                }
                if dt is not None:
                    item["due_at"] = dt.isoformat()
                deadlines.append(item)
        return TriageResult(
            priority_score=score,
            bucket=bucket,
            tldr_bullets=bullets or [subject],
            deadlines=deadlines,
            action_required=str(data.get("action_required") or "")[:400],
            proof_quote=str(data.get("proof_quote") or fallback_quote)[:480],
            proof_source=str(data.get("proof_source") or fallback_source)[:190],
            suggested_reply=str(data.get("suggested_reply") or ""),
            classified_by="gemini",
        )

    async def draft_reply(
        self,
        *,
        user_name: str,
        sender_name: str,
        subject: str,
        body_text: str,
        tone: str,
        extra_instructions: str,
        allow_ai: bool = True,
    ) -> str:
        if not allow_ai or not self.ai_enabled:
            return _default_reply(sender_name, subject, extra_instructions or "reply", tone=tone)
        prompt = f"""Write a clear, natural {tone} email reply on behalf of {user_name}.
Extra instruction: {extra_instructions or 'None'}
Original Sender: {sender_name}
Subject: {subject}
Original Message:
{body_text[:3000]}

Return ONLY the email reply body text."""
        try:
            text = await self._gemini_generate(prompt, json_mode=False)
            if text:
                return text.strip()
        except Exception as exc:
            log.warning("Gemini draft reply fallback: %s", exc)
        return _default_reply(sender_name, subject, extra_instructions or "reply", tone=tone)

    async def answer_inbox_question(
        self, question: str, email_contexts: list[dict[str, Any]], allow_ai: bool = True
    ) -> dict[str, Any]:
        if not email_contexts:
            return {
                "answer": "No matching emails were found in your inbox yet. Sync an email account or upload an archive first.",
                "citations": [],
                "used_ai": False,
            }

        if allow_ai and self.ai_enabled:
            snippets = "\n\n".join(
                f"[{i+1}] Subject: {e['subject']} | From: {e['sender_name']} <{e['sender_email']}> | Date: {e['received_at']}\n"
                f"Body: {e['body_text'][:900]}\nAttachment: {e['attachment_text'][:700]}"
                for i, e in enumerate(email_contexts[:8])
            )
            prompt = f"""Answer the user's question accurately using ONLY the email and PDF attachment excerpts below.
Cite email numbers [1], [2], etc., and quote exact dates, numbers, or venues.

Question: {question}

Emails:
{snippets}
"""
            try:
                answer = await self._gemini_generate(prompt, json_mode=False)
                if answer:
                    return {
                        "answer": answer.strip(),
                        "citations": [
                            {"id": e["id"], "subject": e["subject"], "sender": e["sender_name"] or e["sender_email"]}
                            for e in email_contexts[:5]
                        ],
                        "used_ai": True,
                    }
            except Exception as exc:
                log.warning("Gemini Q&A fallback: %s", exc)

        top = email_contexts[:4]
        lines = ["Based on your synced emails & attachments:"]
        for e in top:
            date_str = (e["received_at"] or "")[:10]
            proof = e["analysis"].get("proof_quote")
            preview = proof or (e["analysis"]["tldr_bullets"][0] if e["analysis"].get("tldr_bullets") else e["snippet"])
            lines.append(f"• **{e['subject']}** ({e['sender_name'] or e['sender_email']}, {date_str}): {preview[:220]}")
        return {
            "answer": "\n".join(lines),
            "citations": [
                {"id": e["id"], "subject": e["subject"], "sender": e["sender_name"] or e["sender_email"]}
                for e in top
            ],
            "used_ai": False,
        }

    async def _gemini_generate(self, prompt: str, json_mode: bool = False) -> str | None:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.gemini_model}:generateContent?key={self.settings.gemini_api_key}"
        )
        gen_cfg: dict[str, Any] = {"temperature": 0.2}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg}
        async with httpx.AsyncClient(timeout=20.0) as client:
            res = await client.post(url, json=payload)
            if res.status_code in (400, 401, 403):
                self._key_rejected = True
                log.warning("Gemini API key rejected (HTTP %d); falling back to local NLP engine.", res.status_code)
            res.raise_for_status()
            data = res.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]
