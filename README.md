# MailBook — Universal Smart Inbox Tracker & Cleaner

**MailBook** solves email overload for everyday users by turning thousands of unread emails and attached PDFs into a calm **Daily Action Brief**, **Grounded Deadline Proofs**, **Two-Way Waiting-On Tracker**, **Inbox Zero Cleaner**, and **Printable Brief PDF**.

## Unique Capabilities
- **1-Step Email Login → Auto-Tracking:** Sign in directly with **Google OAuth**, any **IMAP Email + App Password**, or a **`.mbox`/`.eml` archive**. Newest emails appear in seconds while a background batch worker tracks older history cleanly.
- **Zero-Hallucination Deadline Proofs:** Every extracted deadline quotes the exact verbatim line and source (`Email Body` or `Attachment: filename.pdf`).
- **PDF & Attachment X-Ray:** Uses `PyMuPDF` to read inside attached PDFs and index them for natural-language Q&A (`Ask Inbox`).
- **Two-Way Commitment Tracker:** Tracks requests waiting on **you** AND sent threads **Waiting On Reply** from others.
- **Spy-Pixel Blocker & Strict Local Mode:** Detects and strips hidden `1×1` read-receipt trackers and supports 100% local processing with zero external AI API calls.
- **FOMO-Free Inbox Zero Cleaner:** Groups high-volume senders with subject previews, 1-click Unsubscribe links, 2-way Gmail/IMAP archive sync, and instant **Undo**.

## Quick Start (Local)

1. **Backend:**
   ```bash
   cd backend
   .venv\Scripts\uvicorn.exe app.main:app --reload
   ```
   *(Or double-click `run-backend.bat` on Windows)*

2. **Frontend:**
   ```bash
   cd frontend
   npm run dev
   ```
   *(Or double-click `run-frontend.bat` on Windows)*

3. Open `http://localhost:5173` and click **Sign in with Your Email** (or **Drop .mbox / .eml File**).

## Deploy Anywhere with Docker

```bash
cp .env.example .env
docker compose up -d --build
```
The full production stack (React + FastAPI + PostgreSQL) serves on `http://localhost:8000`.
