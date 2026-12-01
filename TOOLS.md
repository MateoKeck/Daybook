# Assistant tools

The local assistant can list shared tasks, create tasks and timed reminders, inspect configured calendars, and prepare an email draft. Calendar edits, file writes, and SMTP sends require confirmation unless the owner explicitly authorizes the exact action upfront. A tool call returning a draft is distinct from a successful delivery or booking. Provider-specific tools use the same registry and confirmation flow.

## Calendar and shared tasks

Set up Google and iCloud as described in CALENDARS.md. Calendar queries accept an exclusive end date, up to 93 days after the start. The task tools use the same SQLite workspace as the local web app, selected with `DAYBOOK_DATA_DIR`. Due dates are local YYYY-MM-DD, and timed reminders use 24-hour HH:MM. Workspace version checks protect concurrent edits.

## Files

On macOS or Linux, create a dedicated folder and start Daybook with `DAYBOOK_FILES_DIR` set to its absolute path. For example, `mkdir -p "$HOME/Daybook-Files"` then `export DAYBOOK_FILES_DIR="$HOME/Daybook-Files"`. The assistant can list that directory and its visible subdirectories and read, create, or replace UTF-8 text files up to 64 KiB. Choose a real folder with no symlinks in its path. File reads return the SHA-256 digest required for replacement. Writes are atomic and serialized among Daybook clients. Edits made by other programs should be finished before requesting a replacement. Files created and replaced by Daybook are owner-only.

## Email

Drafting returns an unsent RFC 5322 message suitable for saving as a .eml file or opening in a mail client. SMTP sending is optional. Set the following environment variables on the computer running the local companion.

| Variable | Purpose |
|---|---|
| DAYBOOK_SMTP_HOST | Your mail provider’s SMTP hostname |
| DAYBOOK_SMTP_FROM | Sender email address authorized by your provider |
| DAYBOOK_SMTP_TLS | starttls (default) or implicit |
| DAYBOOK_SMTP_PORT | Defaults to 587 for STARTTLS, 465 for implicit TLS |
| DAYBOOK_SMTP_USER | SMTP username when authentication is required |
| DAYBOOK_SMTP_PASSWORD | Provider-issued SMTP credential, supplied together with the username |

Both modes verify the mail server’s TLS certificate. A successful send receipt means the SMTP server accepted the email for delivery. The assistant supports one recipient per send. Keep credentials in the local server environment. When SMTP setup is unavailable, use the draft tool to prepare the message.

## Read-only inbox

To enable inbox tools, set `DAYBOOK_IMAP_HOST`, `DAYBOOK_IMAP_USER`, and `DAYBOOK_IMAP_PASSWORD` for the local server. Optionally set `DAYBOOK_IMAP_PORT` (default 993). The server accepts provider-supported password or app-password authentication over certificate-verified implicit TLS. Accounts requiring OAuth-only IMAP authentication need another integration.

The assistant searches the subject, sender, and date of the newest 50 messages in INBOX and returns up to ten matches. An empty search lists recent messages. Reading a selected message requires both the UID and mailbox version returned by search. It opens the inbox read-only and fetches with BODY.PEEK. Reads use at most the first 64 KiB of the source and return up to 6,000 characters of plain text. HTML is converted to visible text and attachments are omitted. Reading does not mark messages as seen. SMTP credentials and IMAP credentials are configured independently.

## Contact lookup

Set `DAYBOOK_CONTACTS_FILE` to the absolute path of an owner-maintained, UTF-8 CSV or JSON file (up to one MiB). Keep the address book outside the assistant's writable files directory. CSV uses the headers `name,email`. JSON uses a list such as `[{"name":"Alex Lee","email":"alex@example.org"}]`. The lookup searches names and addresses and returns only matching entries. If several addresses match, choose a recipient before sending. If none match, provide the address yourself.

Tools remain visible when their configuration is missing. Their availability reflects local setup; the first request tests the live provider.
