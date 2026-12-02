# jumaa-a5

Monday to Thursday, twice a day (08:30 and 16:30 Muscat), a GitHub Actions workflow checks the Friday-sermon page of the Ministry of Awqaf (mara.gov.om/jumaa). When a new sermon appears it:

1. downloads the PDF;
2. converts it to **A5, at most 8 pages**, with larger text and the original header kept. No word is re-typed: the original words themselves are moved as vector shapes, then the script checks that every word is present and in order;
3. saves the result in `out/` with a fixed link: `https://github.com/lastimam/jumaa-a5/raw/main/out/jumaa-DD-MM-YYYY-A5.pdf`;
4. sends a WhatsApp text message with the link through Mirsal (wac-mirsal), if the Secrets are set.

## Mirsal settings (Settings → Secrets and variables → Actions)
| Secret | Value |
|---|---|
| `MIRSAL_TOKEN` | API key for the wac-mirsal tenant |
| `MIRSAL_TO` | WhatsApp number that receives the notification |
| `MIRSAL_BASE_URL` | Optional. Default: `https://wacmirsal.qantrah.com/api/v1` |
| `MIRSAL_TEXT_PATH` | Optional. Path for sending a text message. Default: `/messages/text` |
| `MIRSAL_TO_FIELD` / `MIRSAL_TEXT_FIELD` | Optional. Field names in the request. Defaults: `to` / `message` |

Without the Secrets the work still happens and the file is saved in `out/`; only the message is skipped.

## Manual run
Actions → jumaa-a5 → Run workflow. You can put a PDF link in `url` to process it immediately.
