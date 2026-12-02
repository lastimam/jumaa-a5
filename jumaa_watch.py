#!/usr/bin/env python3
"""Watch the MARA Friday-sermon page, convert any new sermon to A5, publish it, and send a WhatsApp text with the link via Mirsal
(set "notify": "document" in config.json to send the PDF itself instead).

Run from cron (Mon-Thu, twice a day). Config: config.json next to this file (see config.example.json).
  jumaa_watch.py            normal run
  jumaa_watch.py --init     mark everything currently published as already seen (no sending)
  jumaa_watch.py --test URL process one PDF URL and send it, ignoring the seen-list
"""
import json, os, re, subprocess, sys, datetime, urllib.request, urllib.error, urllib.parse, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(HERE, 'config.json')))
# secrets come from the environment (GitHub Actions secrets) so they never live in the repo
for k, env in (('token', 'MIRSAL_API_KEY'), ('token', 'MIRSAL_TOKEN'), ('to', 'MIRSAL_NOTIFY_TO'), ('to', 'MIRSAL_TO'),
               ('base_url', 'MIRSAL_BASE_URL'), ('text_path', 'MIRSAL_TEXT_PATH')):
    if os.environ.get(env) and not CFG['mirsal'].get('_set_' + k):
        CFG['mirsal'][k] = os.environ[env]; CFG['mirsal']['_set_' + k] = True
SEND_ON = bool(CFG['mirsal'].get('token')) and bool(CFG['mirsal'].get('to')) and 'PUT-' not in CFG['mirsal'].get('token', 'PUT-')
STATE = os.path.join(HERE, 'state.json')
WORK = os.path.join(HERE, 'work'); os.makedirs(WORK, exist_ok=True)
UA = {'User-Agent': 'Mozilla/5.0 (jumaa-a5 watcher)'}


def log(*a):
    print(datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), *a, flush=True)


def get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get('Content-Type', '')


def load_state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {'seen': []}


def save_state(s):
    tmp = STATE + '.tmp'; json.dump(s, open(tmp, 'w'), ensure_ascii=False, indent=1); os.replace(tmp, STATE)


# ------------------------------------------------------------ discovery
def links_from_pages():
    found = []
    for page in CFG['index_urls']:
        try:
            html, _ = get(page)
        except Exception as e:
            log('index fetch failed', page, e); continue
        html = html.decode('utf-8', 'replace')
        for href in re.findall(r'''href\s*=\s*["']([^"']+?\.pdf)["']''', html, re.I):
            u = urllib.parse.urljoin(page, href.strip())
            if re.search(CFG.get('pdf_url_regex', r'jumaa'), u, re.I) and u not in found:
                found.append(u)
    return found


def predicted_links():
    """Fallback: guess next Friday's URL from the Hijri date (pattern .../jumaa1448/DD-MM-1448.pdf)."""
    try:
        from hijridate import Gregorian
    except ImportError:
        return []
    today = datetime.date.today()
    fri = today + datetime.timedelta(days=(4 - today.weekday()) % 7)
    out = []
    for off in (0, -1, 1):          # Oman's calendar can differ from Umm al-Qura by a day
        h = Gregorian(fri.year, fri.month, fri.day).to_hijri()
        d = h.day + off
        if 1 <= d <= 30:
            out.append(CFG['predict_pattern'].format(y=h.year, m=f'{h.month:02d}', d=f'{d:02d}'))
    return out


# ------------------------------------------------------------ send
def send_whatsapp(pdf_path, caption):
    """Send the PDF as a WhatsApp document through the Mirsal (WA-Connect) tenant API.
    Endpoint and field names come from config.json -> "mirsal" so they can be matched to the API
    without touching code."""
    m = CFG['mirsal']
    url = m['base_url'].rstrip('/') + m['document_path']
    fields = {m['to_field']: m['to'], m['caption_field']: caption}
    fields.update(m.get('extra_fields', {}))
    headers = {k: v.format(token=m['token']) for k, v in m['headers'].items()}
    if m.get('mode', 'multipart') == 'multipart':
        bnd = uuid.uuid4().hex; body = b''
        for k, v in fields.items():
            body += f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        name = os.path.basename(pdf_path)
        body += (f'--{bnd}\r\nContent-Disposition: form-data; name="{m["file_field"]}"; '
                 f'filename="{urllib.parse.quote(name)}"\r\nContent-Type: application/pdf\r\n\r\n').encode()
        body += open(pdf_path, 'rb').read() + f'\r\n--{bnd}--\r\n'.encode()
        headers['Content-Type'] = f'multipart/form-data; boundary={bnd}'
    else:   # json with base64 file
        import base64
        fields[m['file_field']] = base64.b64encode(open(pdf_path, 'rb').read()).decode()
        fields[m.get('filename_field', 'filename')] = os.path.basename(pdf_path)
        body = json.dumps(fields).encode(); headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=body, headers={**UA, **headers}, method='POST')
    with urllib.request.urlopen(req, timeout=120) as r:
        resp = r.read().decode('utf-8', 'replace')
    log('mirsal ->', r.status, resp[:300])
    return True


def send_text(text, raise_errors=False):
    """POST {"to","message"} to Mirsal. Success = HTTP 200 and "success": true. Secrets are never logged."""
    m = CFG['mirsal']
    if not m.get('text_path'):
        return False
    url = m['base_url'].rstrip('/') + m['text_path']
    headers = {k: v.format(token=m['token']) for k, v in m['headers'].items()}
    headers['Content-Type'] = 'application/json; charset=utf-8'
    body = json.dumps({m['to_field']: m['to'], m.get('text_field', 'message'): text}, ensure_ascii=False).encode('utf-8')
    try:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers={**UA, **headers}, method='POST'), timeout=30) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        try:
            j = json.loads(raw.decode('utf-8', 'replace'))
        except ValueError:
            j = {}
        if status == 200 and j.get('success') is True:
            log('mirsal: sent (200, success=true)')
            return True
        err = j.get('error') or j.get('message') or raw[:200].decode('utf-8', 'replace')
        raise RuntimeError(f'mirsal HTTP {status}: {err}')
    except Exception as e:
        log('mirsal send failed:', e)
        if raise_errors: raise
        return False


# ------------------------------------------------------------ process
def process(url):
    name = os.path.basename(urllib.parse.urlparse(url).path)          # e.g. 24-06-1448.pdf
    src = os.path.join(WORK, name)
    data, ctype = get(url, timeout=120)
    if not data.startswith(b'%PDF'):
        raise RuntimeError(f'not a PDF ({ctype})')
    open(src, 'wb').write(data)
    if CFG.get('archive_dir'):          # keep the original next to the A5 copy
        ad = os.path.join(HERE, CFG['archive_dir']); os.makedirs(ad, exist_ok=True)
        open(os.path.join(ad, name), 'wb').write(data)
    stem = os.path.splitext(name)[0]
    out = os.path.join(WORK, f'خطبة-الجمعة-{stem}-A5.pdf')
    res_path = os.path.join(WORK, stem + '.json')
    r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'khutba_a5.py'), src, out,
                        '--max-pages', str(CFG.get('max_pages', 8)), '--json', res_path],
                       capture_output=True, text=True, timeout=600)
    if r.returncode not in (0, 2):
        raise RuntimeError('conversion failed: ' + (r.stderr or r.stdout)[-800:])
    res = json.load(open(res_path))
    cap = f"خطبة الجمعة {stem} — نسخة A5 للطباعة ({res['pages']} صفحات، خط ≈{res['font_pt']} نقطة)."
    if CFG.get('notify', 'text') == 'text':
        # publish the A5 file on the server and send a text message with its link
        import shutil
        pub = f'jumaa-{stem}-A5.pdf'
        CFG['public_dir'] = os.path.join(HERE, CFG['public_dir']) if not os.path.isabs(CFG['public_dir']) else CFG['public_dir']
        os.makedirs(CFG['public_dir'], exist_ok=True)
        shutil.copyfile(out, os.path.join(CFG['public_dir'], pub))
        os.chmod(os.path.join(CFG['public_dir'], pub), 0o644)
        cap += '\nللتنزيل: ' + CFG['public_url'].rstrip('/') + '/' + pub
    if not res['ok']:
        cap += '\n⚠️ الفحص الآلي لاحظ ما يستحق المراجعة قبل الطباعة: ' + '؛ '.join(res['problems'])
    cap += '\nالأصل: ' + url
    log('message:\n' + cap)
    if not SEND_ON:
        log('Mirsal secrets not set - WhatsApp message skipped')
    elif CFG.get('notify', 'text') == 'text':
        if not send_text(cap, raise_errors=True):
            raise RuntimeError('mirsal text_path not configured')
    else:
        send_whatsapp(out, cap)
    return res


def main():
    st = load_state()
    if '--test' in sys.argv:
        url = sys.argv[sys.argv.index('--test') + 1]
        log('test', url, process(url)); return
    urls = links_from_pages()
    if '--init' in sys.argv:
        st['seen'] = sorted(set(st['seen']) | set(urls)); save_state(st)
        log('init: marked', len(urls), 'links as seen'); return
    cands = urls + [u for u in predicted_links() if u not in urls]
    for u in cands:
        if u in st['seen']:
            continue
        if u not in urls:            # a guessed URL: only accept it if it really exists
            try:
                data, _ = get(u, timeout=30)
                if not data.startswith(b'%PDF'): continue
            except Exception:
                continue
        log('new sermon', u)
        try:
            res = process(u)
            log('sent', res)
            st['seen'].append(u); save_state(st)
        except Exception as e:
            log('FAILED', u, e)
            fails = st.setdefault('fail', {}); fails[u] = fails.get(u, 0) + 1; save_state(st)
            if fails[u] == 1 and SEND_ON:
                send_text(f'تعذّر تجهيز خطبة الجمعة تلقائيًا: {u}\n{e}')
    log('done;', len(urls), 'links on page')


if __name__ == '__main__':
    main()
