# jumaa-a5

Monday to Thursday, twice a day (08:30 and 16:30 Muscat), a GitHub Actions workflow checks the Friday-sermon page of the Ministry of Awqaf (mara.gov.om/jumaa). When a new sermon appears it:

1. downloads the PDF;
2. converts it to **A5, at most 8 pages**, with larger text and the original header kept. No word is re-typed: the original words themselves are moved as vector shapes, then the script checks that every word is present and in order;
3. saves the result in `out/` with a fixed link: `https://github.com/lastimam/jumaa-a5/raw/main/out/jumaa-DD-MM-YYYY-A5.pdf`;
4. sends a WhatsApp text message with the link through Mirsal (wac-mirsal), if the Secrets are set.

## Mirsal settings (Settings → Secrets and variables → Actions)
| Secret | Value |
|---|---|
| `MIRSAL_API_KEY` | Mirsal API key (sent in the `X-API-Key` header) |
| `MIRSAL_NOTIFY_TO` | Recipient's number: 968 followed by eight digits, no + |

The request is `POST https://ajib.mirsal.om/api/v1/messages/send-text` with body `{"to","message"}`. It counts as successful only with HTTP 200 and `"success": true`. If sending fails (for example 503 "WhatsApp is not connected"), the sermon is not recorded as sent, and the next run tries again.
Without the Secrets the work still happens and the file is saved in `out/`; only the message is skipped.

## Manual run
Actions → jumaa-a5 → Run workflow. You can put a PDF link in `url` to process it immediately.
