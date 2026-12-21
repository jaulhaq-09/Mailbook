"""Generates a clean, printable Action Brief & Document Summary PDF using PyMuPDF Story."""

from __future__ import annotations

import html
import io
from datetime import datetime, timezone
from typing import Any

import pymupdf


def build_digest_pdf(user_name: str, brief: dict[str, Any], emails: list[dict[str, Any]]) -> bytes:
    now_str = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    counts = brief["bucket_counts"]
    tasks = brief["tasks"]

    task_rows = "".join(
        f"<li><strong>{html.escape(t['title'])}</strong>"
        + (f" <span class='badge'>{html.escape(t['due_text'])}</span>" if t.get("due_text") else "")
        + (
            f"<div class='proof'>Proof ({html.escape(t.get('proof_source') or 'Email')}): &ldquo;{html.escape(t['proof_quote'])}&rdquo;</div>"
            if t.get("proof_quote")
            else ""
        )
        + "</li>"
        for t in tasks
    ) or "<li>No pending deadlines extracted.</li>"

    important = [e for e in emails if e["analysis"]["priority_score"] >= 6][:20]
    email_cards = []
    for e in important:
        ana = e["analysis"]
        bullets_html = "".join(f"<li>{html.escape(b)}</li>" for b in ana["tldr_bullets"])
        atts = ", ".join(e["attachment_names"])
        att_html = f"<div class='meta'>Attachments: {html.escape(atts)}</div>" if atts else ""
        proof_html = (
            f"<div class='proof'>Source ({html.escape(ana['proof_source'] or 'Email')}): &ldquo;{html.escape(ana['proof_quote'])}&rdquo;</div>"
            if ana.get("proof_quote")
            else ""
        )
        email_cards.append(
            f"""
            <div class="card">
              <div class="card-head">
                <span class="pill">{html.escape(ana['bucket'].upper())} &bull; P{ana['priority_score']}</span>
                <span class="date">{html.escape((e['received_at'] or '')[:10])}</span>
              </div>
              <h3>{html.escape(e['subject'])}</h3>
              <div class="meta">From: {html.escape(e['sender_name'] or e['sender_email'])} &lt;{html.escape(e['sender_email'])}&gt;</div>
              {att_html}
              <ul>{bullets_html}</ul>
              {proof_html}
            </div>
            """
        )

    cards_html = "\n".join(email_cards) or "<p>No priority emails currently active.</p>"

    doc_html = f"""
    <!DOCTYPE html>
    <html>
    <head>
      <style>
        body {{ font-family: Helvetica, Arial, sans-serif; color: #0f172a; font-size: 10.5pt; line-height: 1.45; }}
        .header {{ border-bottom: 2px solid #2563eb; padding-bottom: 10px; margin-bottom: 16px; }}
        h1 {{ margin: 0; color: #1d4ed8; font-size: 20pt; }}
        .sub {{ color: #64748b; font-size: 9.5pt; margin-top: 4px; }}
        .stats {{ background: #eff6ff; padding: 10px 12px; border-radius: 6px; margin-bottom: 16px; font-size: 9.5pt; }}
        h2 {{ color: #0f172a; font-size: 13pt; border-left: 4px solid #2563eb; padding-left: 8px; margin: 16px 0 8px; }}
        .card {{ border: 1px solid #cbd5e1; border-radius: 6px; padding: 10px 12px; margin-bottom: 10px; page-break-inside: avoid; }}
        .card-head {{ font-size: 8.5pt; color: #2563eb; font-weight: bold; margin-bottom: 4px; }}
        .date {{ color: #64748b; font-weight: normal; margin-left: 8px; }}
        h3 {{ margin: 2px 0 4px; font-size: 11pt; color: #0f172a; }}
        .meta {{ font-size: 8.8pt; color: #64748b; margin-bottom: 4px; }}
        .proof {{ font-size: 8.5pt; color: #334155; background: #f8fafc; padding: 4px 8px; border-left: 2px solid #94a3b8; margin-top: 4px; }}
        ul {{ margin: 4px 0 0 18px; padding: 0; }}
        li {{ margin-bottom: 3px; }}
        .badge {{ background: #fee2e2; color: #b91c1c; padding: 1px 6px; border-radius: 4px; font-size: 8.5pt; font-weight: bold; }}
      </style>
    </head>
    <body>
      <div class="header">
        <h1>MailBook Action Brief &amp; Digest</h1>
        <div class="sub">Prepared for {html.escape(user_name)} &bull; Generated {now_str}</div>
      </div>

      <div class="stats">
        <strong>Inbox Summary:</strong> {brief['total_active']} active emails &mdash;
        Urgent: <strong>{counts['urgent']}</strong> &bull;
        People: <strong>{counts['people']}</strong> &bull;
        Documents &amp; Bills: <strong>{counts['documents']}</strong> &bull;
        Updates: <strong>{counts['updates']}</strong> &bull;
        Noise Filtered: <strong>{counts['noise']}</strong> &bull;
        Spy Trackers Blocked: <strong>{brief.get('trackers_blocked_total', 0)}</strong>
      </div>

      <h2>Upcoming Deadlines &amp; Action Checklist</h2>
      <ul>{task_rows}</ul>

      <h2>Priority Emails &amp; Document Summaries</h2>
      {cards_html}
    </body>
    </html>
    """

    story = pymupdf.Story(html=doc_html)
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (36, 36, -36, -36)
    buf = io.BytesIO()
    dw = pymupdf.DocumentWriter(buf)
    more = True
    while more:
        dev = dw.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev, None)
        dw.end_page()
    dw.close()
    return buf.getvalue()
