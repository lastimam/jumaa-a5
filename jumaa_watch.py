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
def _clean_number(n):
    d = re.sub(r'\D', '', n or '')          # drop +, spaces, dashes, newlines
    if d.startswith('00'): d = d[2:]
    if len(d) == 8: d = '968' + d            # local Omani number
    return d
CFG['mirsal']['to'] = _clean_number(CFG['mirsal'].get('to'))
NUM_SHAPE = f"{len(CFG['mirsal']['to'])} digits, starts {CFG['mirsal']['to'][:3]}" if CFG['mirsal']['to'] else 'empty'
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
def _post(path, payload, timeout=30, need_sent=False):
    """POST JSON to Mirsal. Success = HTTP 200 and "success": true. Secrets are never logged."""
    m = CFG['mirsal']
    url = m['base_url'].rstrip('/') + path
    headers = {k: v.format(token=m['token']) for k, v in m['headers'].items()}
    headers['Content-Type'] = 'application/json; charset=utf-8'
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers={**UA, **headers}, method='POST'), timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        j = json.loads(raw.decode('utf-8', 'replace'))
    except ValueError:
        j = {}
    if status == 200 and j.get('success') is True and (not need_sent or (j.get('data') or {}).get('status') == 'sent'):
        return True
    raise RuntimeError(f"mirsal HTTP {status}: {j.get('error') or j.get('message') or raw[:200].decode('utf-8', 'replace')}")


def send_document(file_url, file_name, caption):
    m = CFG['mirsal']
    _post(m['document_path'], {m['to_field']: m['to'], 'documentUrl': file_url, 'mimetype': 'application/pdf',
                               'fileName': file_name, 'caption': caption}, timeout=90, need_sent=True)
    log('mirsal: document sent (200, success=true)')


def send_text(text, raise_errors=False):
    m = CFG['mirsal']
    if not m.get('text_path'):
        return False
    try:
        _post(m['text_path'], {m['to_field']: m['to'], m.get('text_field', 'message'): text})
        log('mirsal: text sent (200, success=true)')
        return True
    except Exception as e:
        log('mirsal text failed:', e)
        if raise_errors: raise
        return False


def publish(path):
    """Commit + push the A5 file so its public URL exists before Mirsal fetches it (CI only)."""
    if not os.environ.get('GITHUB_ACTIONS'):
        return
    rel = os.path.relpath(path, HERE)
    def g(*a): return subprocess.run(['git', '-C', HERE, *a], capture_output=True, text=True)
    g('add', rel)
    if g('diff', '--cached', '--quiet').returncode == 0:
        return
    g('-c', 'user.name=jumaa-a5 bot', '-c', 'user.email=actions@users.noreply.github.com', 'commit', '-q', '-m', f'Add {os.path.basename(path)}')
    for _ in range(3):
        g('pull', '--rebase', '-q')
        if g('push', '-q').returncode == 0:
            return
    raise RuntimeError('git push of the A5 file failed')


def wait_public(url, tries=24):
    import time
    for _ in range(tries):
        try:
            data, _ = get(url, timeout=30)
            if data.startswith(b'%PDF'):
                return True
        except Exception:
            pass
        time.sleep(5)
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
    pub = f'jumaa-{stem}-A5.pdf'
    pubdir = CFG['public_dir'] if os.path.isabs(CFG['public_dir']) else os.path.join(HERE, CFG['public_dir'])
    os.makedirs(pubdir, exist_ok=True)
    import shutil
    shutil.copyfile(out, os.path.join(pubdir, pub))
    link = CFG['public_url'].rstrip('/') + '/' + pub
    cap = f"خطبة الجمعة {stem} — نسخة A5 للطباعة ({res['pages']} صفحات)"
    if not res['ok']:
        cap += '\n⚠️ الفحص الآلي لاحظ ما يستحق المراجعة قبل الطباعة: ' + '؛ '.join(res['problems'])
    if not SEND_ON:
        log('Mirsal secrets not set - WhatsApp message skipped')
        return res
    publish(os.path.join(pubdir, pub))
    if os.environ.get('GITHUB_ACTIONS') and not wait_public(link):
        raise RuntimeError('A5 file not reachable at its public URL yet')
    try:
        send_document(link, pub, cap)
    except Exception as e:
        log('document send failed, falling back to a text link:', e)
        try:
            send_text(cap + '\nللتنزيل: ' + link, raise_errors=True)
        except Exception as e2:
            raise RuntimeError(f'document: {e} | text: {e2}')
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
            fails = st.setdefault('fail', {}); fails[u] = fails.get(u, 0) + 1
            st.setdefault('last_error', {})[u] = f"{datetime.datetime.now():%Y-%m-%d %H:%M} {e} [to: {NUM_SHAPE}]"[:300]
            save_state(st)
            if fails[u] == 1 and SEND_ON:
                send_text(f'تعذّر تجهيز خطبة الجمعة تلقائيًا: {u}\n{e}')
    log('done;', len(urls), 'links on page')


if __name__ == '__main__':
    main()
