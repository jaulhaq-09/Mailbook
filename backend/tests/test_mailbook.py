from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from unittest.mock import AsyncMock, patch

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.connectors.base import ParsedEmail


@pytest.fixture
def client(tmp_path) -> TestClient:
    db_file = tmp_path / "test_mailbook.db"
    settings = Settings(
        data_dir=tmp_path / "data",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        gemini_api_key=None,
    )
    app = create_app(settings)
    with TestClient(app) as c:
        yield c


def test_health_endpoint(client: TestClient) -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_one_step_imap_email_login_trackers_waiting_on_and_cleaner(client: TestClient) -> None:
    now = datetime.now(timezone.utc)
    fake_emails = [
        ParsedEmail(
            external_id="msg-urgent-1",
            thread_id="thr-contract",
            sender_name="HR Team",
            sender_email="hr@company.com",
            subject="Urgent: Offer Letter & Onboarding Deadline",
            snippet="Please sign and return before 28 Dec 2026.",
            body_text="Hello,\nPlease sign and return your signed contract before 28 Dec 2026 5:00 PM.",
            attachment_names=["Offer_Package.pdf"],
            attachment_text="[Offer_Package.pdf]\nJoining Date: 05 Jan 2027. Submit ID proof by 28 Dec 2026.",
            received_at=now - timedelta(hours=2),
        ),
        ParsedEmail(
            external_id="msg-sent-waiting",
            thread_id="thr-invoice-wait",
            sender_name="Alex",
            sender_email="alex@gmail.com",
            recipient_email="vendor@supplies.com",
            direction="sent",
            subject="Re: Invoice #442 Approval Status",
            snippet="Could you please confirm if invoice #442 is approved?",
            body_text="Hi team, could you please confirm when invoice #442 will be cleared?",
            received_at=now - timedelta(days=2),
            is_read=True,
        ),
        ParsedEmail(
            external_id="msg-promo-1",
            thread_id="thr-promo-1",
            sender_name="ShopNow Deals",
            sender_email="deals@shopnow.com",
            subject="Flash Sale 50% OFF Today Only!",
            snippet="Grab 50% off coupon inside.",
            body_text="Flash sale 50% off coupon! Unsubscribe below.",
            headers={"list-unsubscribe": "<https://shopnow.com/unsub>", "precedence": "bulk"},
            unsubscribe_url="https://shopnow.com/unsub",
            trackers_blocked=3,
            received_at=now - timedelta(hours=4),
        ),
    ]

    with (
        patch("app.api.auth.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.inbox.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.inbox.fetch_imap_messages", new=AsyncMock(return_value=(fake_emails, 3))),
        patch("app.services.inbox.imap_archive", new=AsyncMock(return_value=None)),
    ):
        res = client.post(
            "/api/v1/auth/email-login",
            json={"email_address": "alex@gmail.com", "password": "app-password-123"},
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["user"]["email"] == "alex@gmail.com"
        assert body["user"]["auth_provider"] == "imap"
        assert body["account"]["provider"] == "imap"
        headers = {"Authorization": f"Bearer {body['token']}"}

        # Check Today's Brief stats (including tracker count & Waiting-On count)
        brief = client.get("/api/v1/brief", headers=headers).json()
        assert brief["total_active"] == 2  # 2 incoming messages
        assert brief["trackers_blocked_total"] == 3
        assert brief["waiting_on_count"] == 1
        assert brief["bucket_counts"]["urgent"] == 1
        assert brief["bucket_counts"]["noise"] == 1

        # Verify Grounded Provenance Proof & Countdown due_at on urgent message
        urgent = brief["must_do"][0]
        assert "28 Dec 2026" in urgent["analysis"]["proof_quote"]
        assert urgent["analysis"]["proof_source"] in ("Email Body", "Attachment: Offer_Package.pdf")
        assert urgent["analysis"]["deadlines"][0]["due_at"]
        assert brief["tasks"][0]["due_at"]

        # Verify Waiting-On Reply tracker and resolving it
        waiting = client.get("/api/v1/waiting-on", headers=headers).json()
        assert len(waiting) == 1
        assert "Invoice #442" in waiting[0]["subject"]
        client.patch(f"/api/v1/emails/{waiting[0]['id']}", json={"waiting_on_reply": False}, headers=headers)
        assert len(client.get("/api/v1/waiting-on", headers=headers).json()) == 0

        # Verify manual task parses due_at countdown and /reanalyze runs cleanly
        manual_task = client.post(
            "/api/v1/tasks",
            json={"title": "Submit Tax Docs", "due_text": "29 Dec 2026 5:00 PM"},
            headers=headers,
        ).json()
        assert manual_task["due_at"]
        re_res = client.post("/api/v1/reanalyze", headers=headers)
        assert re_res.status_code == 200
        assert re_res.json()["updated"] >= 1

        # Verify Inbox Zero Cleaner grouping, Sender Archive, and 1-Click Undo
        senders = client.get("/api/v1/cleaner/senders", headers=headers).json()
        assert len(senders) == 1
        assert senders[0]["sender_email"] == "deals@shopnow.com"
        assert senders[0]["unsubscribe_url"] == "https://shopnow.com/unsub"

        arch = client.post(
            "/api/v1/cleaner/sender-archive",
            json={"sender_email": "deals@shopnow.com"},
            headers=headers,
        ).json()
        assert arch["archived"] == 1
        assert arch["batch_id"]

        # Confirm cleaner is now empty
        assert len(client.get("/api/v1/cleaner/senders", headers=headers).json()) == 0

        # Undo restore
        undo = client.post("/api/v1/cleaner/undo-archive", json={"batch_id": arch["batch_id"]}, headers=headers).json()
        assert undo["restored"] == 1
        assert len(client.get("/api/v1/cleaner/senders", headers=headers).json()) == 1


def test_archive_login_pdf_xray_privacy_and_wipe(client: TestClient) -> None:
    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "Tax Invoice due before 30 Dec 2026. Total Rs 4500.")
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    msg = EmailMessage()
    msg["Subject"] = "Monthly Utility Bill & Invoice"
    msg["From"] = "Billing <billing@utility.com>"
    msg["To"] = "user@example.com"
    msg["Message-ID"] = "<bill-99@utility.com>"
    msg.set_content("<html><body>Please see attached PDF.<img width='1' height='1' src='https://track.example/wf/open?id=1'></body></html>", subtype="html")
    msg.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename="Utility_Bill.pdf")

    res = client.post(
        "/api/v1/auth/archive-login",
        files={"file": ("bill.eml", msg.as_bytes(), "message/rfc822")},
        data={"email_address": "user@example.com"},
    )
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    emails = client.get("/api/v1/emails", headers=headers).json()
    assert len(emails) == 1
    assert emails[0]["trackers_blocked"] == 1
    assert "30 Dec 2026" in emails[0]["attachment_text"]
    assert emails[0]["analysis"]["proof_source"] == "Attachment: Utility_Bill.pdf"

    # Toggle Strict Local Privacy
    prof = client.patch("/api/v1/auth/profile", json={"strict_local_privacy": True}, headers=headers).json()
    assert prof["user"]["strict_local_privacy"] is True

    # Ask Inbox Q&A searches PDF attachment text
    ask = client.post("/api/v1/ask", json={"question": "When is the Tax Invoice due?"}, headers=headers).json()
    assert "Utility" in ask["answer"] or "30 Dec 2026" in ask["answer"]

    # Download Brief PDF
    pdf = client.get("/api/v1/digest/pdf", headers=headers)
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")

    # Full Wipe Data
    wipe = client.delete("/api/v1/auth/me", headers=headers)
    assert wipe.status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_false_deadlines_paid_promos_and_safe_cleaner(client: TestClient) -> None:
    now = datetime.now(timezone.utc)
    sample_emails = [
        # 1. NexusSchedule approval notice containing a quoted historical date should NOT create a fake deadline
        ParsedEmail(
            external_id="erp-approved-1",
            uid="10",
            thread_id="t10",
            direction="incoming",
            sender_name="NexusSchedule",
            sender_email="noreply@nexusschedule.app",
            recipient_email="student@bmsit.in",
            subject='Event "Students Achievements (1) - 2026-12-02" was approved',
            snippet='Your event "Students Achievements (1) - 2026-12-02" was approved by Admin.',
            body_text='Hello, Your event "Students Achievements (1) - 2026-12-02" was approved.',
            attachment_names=[],
            attachment_text="",
            headers={"list-unsubscribe": "<https://example.com/unsub>"},
            unsubscribe_url="https://example.com/unsub",
            trackers_blocked=0,
            received_at=now,
            is_read=False,
        ),
        # 2. Paid training/internship blast mentioning 'shortlisted' + 'applicable program fees' -> noise
        ParsedEmail(
            external_id="paid-promo-1",
            uid="11",
            thread_id="t11",
            direction="incoming",
            sender_name="VelNexaa Team",
            sender_email="vtu17759@veltech.edu.in",
            recipient_email="student@bmsit.in",
            subject="Congrats ! You're shortlisted for the VelNexaa Summer Internship program",
            snippet="Please review the applicable program fees and register.",
            body_text="Warm greetings! Congratulations, please review the applicable program fees and book your seat.",
            attachment_names=[],
            attachment_text="",
            headers={},
            unsubscribe_url="",
            trackers_blocked=0,
            received_at=now,
            is_read=False,
        ),
        # 3. Real Classroom deadline with List-Unsubscribe header must NOT appear in Clean Up
        ParsedEmail(
            external_id="classroom-due-1",
            uid="12",
            thread_id="t12",
            direction="incoming",
            sender_name="Bhavya G (Classroom)",
            sender_email="no-reply@classroom.google.com",
            recipient_email="student@bmsit.in",
            subject="Due tomorrow: Assignment 1",
            snippet="Please submit before tomorrow.",
            body_text="New assignment posted: submit due tomorrow before 5 PM.",
            attachment_names=[],
            attachment_text="",
            headers={"list-unsubscribe": "<https://classroom.google.com/unsub>"},
            unsubscribe_url="https://classroom.google.com/unsub",
            trackers_blocked=0,
            received_at=now,
            is_read=False,
        ),
    ]

    with (
        patch("app.api.auth.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.inbox.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.inbox.fetch_imap_messages", new=AsyncMock(return_value=(sample_emails, 3))),
    ):
        login = client.post(
            "/api/v1/auth/email-login",
            json={"email_address": "student@bmsit.in", "password": "app-password"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        emails = client.get("/api/v1/emails", headers=headers).json()
        by_ext = {e["subject"]: e for e in emails}
        assert by_ext['Event "Students Achievements (1) - 2026-12-02" was approved']["analysis"]["deadlines"] == []
        assert by_ext["Congrats ! You're shortlisted for the VelNexaa Summer Internship program"]["analysis"]["bucket"] == "noise"
        assert by_ext["Due tomorrow: Assignment 1"]["analysis"]["bucket"] == "urgent"

        # Clean Up must NOT list Classroom or NexusSchedule updates
        cleaner_emails = [s["sender_email"] for s in client.get("/api/v1/cleaner/senders", headers=headers).json()]
        assert "no-reply@classroom.google.com" not in cleaner_emails
        assert "vtu17759@veltech.edu.in" in cleaner_emails

        # Fake event approval date must NOT create an overdue task
        tasks = client.get("/api/v1/tasks", headers=headers).json()
        assert not any("Students Achievements" in t["title"] for t in tasks)
        assert any("Assignment 1" in t["title"] for t in tasks)


def test_friendly_imap_login_errors_and_app_password_spaces(client: TestClient) -> None:
    with patch(
        "app.api.auth.test_imap_connection",
        new=AsyncMock(side_effect=Exception("b'[AUTHENTICATIONFAILED] Invalid credentials (Failure)'")),
    ):
        res = client.post(
            "/api/v1/auth/email-login",
            json={"email_address": "user@gmail.com", "password": "mypassword"},
        )
        assert res.status_code == 401
        detail = res.json()["detail"]
        assert "b'[" not in detail
        assert "AUTHENTICATIONFAILED" not in detail
        assert "Continue with Google" in detail or "16-character" in detail

    # Copy-pasted 16-char Gmail App Password with spaces should be stripped automatically
    captured: list[str] = []

    async def _capture(creds):
        captured.append(creds["password"])

    with (
        patch("app.api.auth.test_imap_connection", new=_capture),
        patch("app.services.inbox.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.inbox.fetch_imap_messages", new=AsyncMock(return_value=([], 0))),
    ):
        ok = client.post(
            "/api/v1/auth/email-login",
            json={"email_address": "user@gmail.com", "password": "abcd efgh ijkl mnop"},
        )
        assert ok.status_code == 200
        assert captured == ["abcdefghijklmnop"]


def test_account_register_login_and_then_connect_mailbox(client: TestClient) -> None:
    # 1. Register a MailBook account stored in DB
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Jaul Haq", "email": "jaul.app@example.com", "password": "secret-password-123"},
    )
    assert reg.status_code == 200, reg.text
    assert reg.json()["user"]["email"] == "jaul.app@example.com"
    assert reg.json()["user"]["auth_provider"] == "password"

    # Duplicate signup returns 400
    dup = client.post(
        "/api/v1/auth/register",
        json={"name": "Jaul", "email": "jaul.app@example.com", "password": "another-password"},
    )
    assert dup.status_code == 400

    # Wrong password returns 401
    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "jaul.app@example.com", "password": "wrong-password"},
    )
    assert bad.status_code == 401

    # Valid login succeeds with 0 initial connected mailboxes
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "jaul.app@example.com", "password": "secret-password-123"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.get("/api/v1/accounts", headers=headers).json() == []

    # 2. User connects the email they want to track inside the app
    with (
        patch("app.services.inbox.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.inbox.fetch_imap_messages", new=AsyncMock(return_value=([], 0))),
    ):
        acc = client.post(
            "/api/v1/accounts/imap",
            json={"email_address": "tracked@outlook.com", "password": "mailbox-app-password"},
            headers=headers,
        )
        assert acc.status_code == 200, acc.text
        assert acc.json()["account"]["email_address"] == "tracked@outlook.com"
        assert len(client.get("/api/v1/accounts", headers=headers).json()) == 1


def test_mx_auto_detection_resolves_google_workspace_domain(client: TestClient) -> None:
    with (
        patch("app.services.connectors.imap._query_mx_hosts", return_value=["aspmx.l.google.com"]),
        patch(
            "app.api.auth.test_imap_connection",
            new=AsyncMock(side_effect=Exception("b'[AUTHENTICATIONFAILED] Invalid credentials'")),
        ),
    ):
        res = client.post(
            "/api/v1/auth/email-login",
            json={"email_address": "student@bmsit.in", "password": "normalpassword"},
        )
        assert res.status_code == 401
        detail = res.json()["detail"]
        assert "Google Workspace" in detail
        assert "imap.bmsit.in" not in detail


def test_multi_mailbox_tracking_and_account_filtering(client: TestClient) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Multi User", "email": "multi@example.com", "password": "secret-password-123"},
    )
    assert reg.status_code == 200
    headers = {"Authorization": f"Bearer {reg.json()['token']}"}

    now = datetime.now(timezone.utc)
    mail_a = [
        ParsedEmail(
            external_id="a-1",
            thread_id="ta1",
            sender_name="Dean Office",
            sender_email="dean@college.edu",
            subject="Exam Hall Ticket",
            snippet="Download before tomorrow.",
            body_text="Urgent exam hall ticket notice due tomorrow.",
            received_at=now,
        )
    ]
    mail_b = [
        ParsedEmail(
            external_id="b-1",
            thread_id="tb1",
            sender_name="Alex HR",
            sender_email="alex@startup.io",
            subject="Offer discussion",
            snippet="Quick call?",
            body_text="Could you reply with your availability tomorrow?",
            received_at=now,
        )
    ]

    with (
        patch("app.services.inbox.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.connectors.imap._query_mx_hosts", return_value=[]),
        patch("app.services.inbox.fetch_imap_messages", new=AsyncMock(return_value=(mail_a, 1))),
    ):
        r1 = client.post(
            "/api/v1/accounts/imap",
            json={"email_address": "college@zoho.com", "password": "pw1"},
            headers=headers,
        )
        assert r1.status_code == 200
        acc1_id = r1.json()["account"]["id"]

    with (
        patch("app.services.inbox.test_imap_connection", new=AsyncMock(return_value=None)),
        patch("app.services.connectors.imap._query_mx_hosts", return_value=[]),
        patch("app.services.inbox.fetch_imap_messages", new=AsyncMock(return_value=(mail_b, 1))),
    ):
        r2 = client.post(
            "/api/v1/accounts/imap",
            json={"email_address": "work@yahoo.com", "password": "pw2"},
            headers=headers,
        )
        assert r2.status_code == 200
        acc2_id = r2.json()["account"]["id"]

    # Combined list has both mailboxes + account_email metadata
    all_emails = client.get("/api/v1/emails", headers=headers).json()
    assert len(all_emails) == 2
    assert {e["account_email"] for e in all_emails} == {"college@zoho.com", "work@yahoo.com"}

    # Filtered list + brief return only selected mailbox
    only_a = client.get(f"/api/v1/emails?account_id={acc1_id}", headers=headers).json()
    assert len(only_a) == 1 and only_a[0]["subject"] == "Exam Hall Ticket"

    brief_b = client.get(f"/api/v1/brief?account_id={acc2_id}", headers=headers).json()
    assert brief_b["total_active"] == 1
