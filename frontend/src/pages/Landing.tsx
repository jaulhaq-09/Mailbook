import { CountdownBadge } from '../components/CountdownBadge'

interface Props {
  onLogin: () => void
  onArchive: () => void
}

export function Landing({ onLogin, onArchive }: Props) {
  const sampleDue = new Date(Date.now() + 4 * 3600 * 1000 + 18 * 60000).toISOString()
  return (
    <div className="landing-scroll">
      <div className="landing">
        <section className="hero">
          <div className="hero-copy">
            <span className="eyebrow">Calm Control Over Thousands of Real Emails</span>
            <h1>
              Sign in with your email. <em>Take back your inbox.</em>
            </h1>
            <p>
              Stop scrolling past thousands of unread messages, missing deadlines buried in PDF attachments, or losing track
              of unanswered replies. Connect Gmail, Outlook, or any IMAP inbox in one step.
            </p>
            <div className="hero-cta">
              <button type="button" className="btn primary big" onClick={onLogin}>
                Get Started &mdash; Free
              </button>
              <button type="button" className="btn big" onClick={onArchive}>
                Drop .mbox / .eml File
              </button>
            </div>
            <ul className="hero-points">
              <li>Zero-hallucination deadline proofs</li>
              <li>Reads attached PDFs automatically</li>
              <li>Blocks hidden spy tracking pixels</li>
            </ul>
          </div>

          <div className="hero-preview" aria-hidden="true">
            <div className="mock-card urgent">
              <div className="mock-top">
                <span className="pill urgent">IMPORTANT</span>
                <CountdownBadge dueAt={sampleDue} />
              </div>
              <strong>Signed Offer Contract &amp; ID Verification</strong>
              <div className="mock-proof">
                Source: <b>Offer_Package.pdf</b> &mdash; &ldquo;Submit signed copy before 5:00 PM.&rdquo;
              </div>
            </div>

            <div className="mock-card wait">
              <div className="mock-top">
                <span className="pill people">WAITING ON REPLY</span>
                <span>Sent 2 days ago</span>
              </div>
              <strong>Re: Invoice #442 Approval Status</strong>
              <p>Vendor hasn&apos;t replied yet &bull; 1-click Follow-up draft ready</p>
            </div>

            <div className="mock-card clean">
              <div className="mock-top">
                <span className="pill noise">INBOX ZERO CLEANER</span>
                <span>3 spy trackers blocked</span>
              </div>
              <strong>482 Newsletters from 14 Senders Ready to Clean</strong>
              <p>Preview, safe unsubscribe, and archive in one click with Undo</p>
            </div>
          </div>
        </section>

        <section className="metrics" aria-label="Architecture highlights">
          <div>
            <strong>1-Step Login</strong>
            <span>Google OAuth, IMAP App Password, or .mbox</span>
          </div>
          <div>
            <strong>PDF X-Ray</strong>
            <span>Extracts due dates hidden inside attachments</span>
          </div>
          <div>
            <strong>2-Way Sync</strong>
            <span>Replies, Read &amp; Archive update your real inbox</span>
          </div>
        </section>

        <section className="block" id="why-different">
          <h2>What MailBook does that standard clients miss</h2>
          <div className="feat-grid">
            <div className="feat">
              <h3>Grounded Deadline Proofs</h3>
              <p>
                AI shouldn&apos;t ask you to blindly trust it. Every extracted task quotes the exact sentence and file
                (<em>Email Body</em> or <em>Contract.pdf</em>) where it came from.
              </p>
            </div>
            <div className="feat">
              <h3>Two-Way Commitment Tracker</h3>
              <p>
                Tracks both requests waiting on <strong>you</strong> and sent emails waiting on <strong>others</strong>,
                suggesting polite follow-ups when threads go cold.
              </p>
            </div>
            <div className="feat">
              <h3>Spy-Pixel Blocker &amp; Privacy Lock</h3>
              <p>
                Strips invisible 1&times;1 open trackers from marketing emails and lets you toggle{' '}
                <strong>Strict Local Mode</strong> so zero email content leaves your server.
              </p>
            </div>
            <div className="feat">
              <h3>FOMO-Free Inbox Zero Cleaner</h3>
              <p>
                Groups high-volume senders by message count with subject previews, 1-click unsubscribe links, and instant{' '}
                <strong>Undo</strong> so you never lose anything important.
              </p>
            </div>
          </div>
        </section>

        <section className="block" id="how-it-works">
          <h2>Three steps from clutter to clarity</h2>
          <div className="steps-grid">
            <article className="step-card">
              <span className="step-num">1</span>
              <h3>Log In With Your Email</h3>
              <p>Connect directly via Google OAuth, any IMAP Email + App Password, or drop a .mbox/.eml export.</p>
            </article>
            <article className="step-card">
              <span className="step-num">2</span>
              <h3>Instant + Batched Tracking</h3>
              <p>Your newest 30 emails appear in ~2 seconds while background batch sync tracks thousands more cleanly.</p>
            </article>
            <article className="step-card">
              <span className="step-num">3</span>
              <h3>Act &amp; Clean in 2 Minutes</h3>
              <p>Reply with AI drafts, check off proof-backed deadlines, ask Inbox Q&amp;A, and sweep noisy senders.</p>
            </article>
          </div>
        </section>

        <section className="block narrow" id="faq">
          <h2>Privacy &amp; Technical FAQ</h2>
          <div className="faq-list">
            <details>
              <summary>How does MailBook handle 2,000+ emails without crashing or high AI costs?</summary>
              <p>
                MailBook uses a 3-Tier Funnel: deterministic rules &amp; headers filter ~75% of noise locally for $0,
                PyMuPDF + local NLP extract deadlines &amp; PDFs locally, and Gemini AI only enriches important threads.
                Historical mailboxes sync asynchronously in small batches.
              </p>
            </details>
            <details>
              <summary>Are my email credentials or data ever shared or sold?</summary>
              <p>
                No. OAuth tokens and App Passwords are encrypted at rest with Fernet AES encryption. You can enable
                Strict Local Mode anytime or wipe all synced emails and credentials in one click.
              </p>
            </details>
          </div>
        </section>
      </div>
    </div>
  )
}
