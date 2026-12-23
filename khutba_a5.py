#!/usr/bin/env python3
"""Re-flow a MARA (Oman) Friday-sermon PDF from A4 to A5 with larger text.

Nothing is re-typed: every word is cropped from the original PDF as vector
content and re-placed, so the text, diacritics and Quranic script stay exactly
as published. Header (alternating date/title), basmala + title and footnotes are
kept. All positions are detected automatically from the source PDF.

usage: khutba_a5.py SRC.pdf OUT.pdf [--max-pages 8]
exit 0 = ok, 2 = produced but self-check failed (needs a human look), 1 = error
"""
import sys, json, argparse
import numpy as np
import pymupdf as fitz

Z = 8                      # raster px per pt for measuring ink
INK = 200                  # gray threshold
A5W, A5H = 419.53, 595.28
ML, MR, MT, MB, HT = 24, 24, 40, 34, 10
CW = A5W - ML - MR
import os
FONT = next((f for f in ('/usr/share/fonts/truetype/freefont/FreeSerif.ttf',
                         '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
                         '/usr/share/fonts/dejavu/DejaVuSans.ttf',
                         '/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf') if os.path.exists(f)), None)
if FONT is None:
    sys.exit('need a font with Arabic-Indic digits: apt install fonts-freefont-ttf  (or fonts-dejavu-core)')
AD = '٠١٢٣٤٥٦٧٨٩'


def txt(s):
    return ''.join(c['c'] for c in s['chars'])


def raster(p):
    pix = p.get_pixmap(matrix=fitz.Matrix(Z, Z), colorspace=fitz.csGRAY)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w).copy()


def ink_bbox(img, x0, y0, x1, y1):
    a = img[max(0, int(y0 * Z)):int(y1 * Z), max(0, int(x0 * Z)):int(x1 * Z)] < INK
    ys = np.where(a.any(1))[0]; xs = np.where(a.any(0))[0]
    if not len(ys):
        return None
    return (x0 + xs[0] / Z, y0 + ys[0] / Z, x0 + (xs[-1] + 1) / Z, y0 + (ys[-1] + 1) / Z)


def is_deco(s):
    # header/footer ornament strips: decorative font at small size
    # (the same font is used at body size for the Quranic brackets)
    return 'Arabesque' in s['font'] and s['size'] < 10


# ------------------------------------------------------------------ analysis
def analyse_page(pno, p):
    rd = p.get_text('rawdict')
    spans = [s for b in rd['blocks'] if b['type'] == 0 for l in b['lines'] for s in l['spans'] if s['chars']]
    img = raster(p)
    info = {}
    # ---- running header
    hs = [s for s in spans if s['origin'][1] < 80 and txt(s).strip()]
    deco = [s for s in hs if is_deco(s)]
    if not deco:
        raise RuntimeError(f'page {pno+1}: header decoration not found')
    dx0 = min(s['bbox'][0] for s in deco); dx1 = max(s['bbox'][2] for s in deco)
    dy0 = min(s['bbox'][1] for s in deco); dy1 = max(s['bbox'][3] for s in deco)
    db = ink_bbox(img, dx0, dy0 - 4, dx1, dy1 + 4)
    hbot = db[3] + 8
    tb = ink_bbox(img, 15, 15, dx0 - 1, hbot)
    info['hdr_text'] = [tb[0] - 0.6, tb[1] - 0.6, min(tb[2] + 0.6, dx0 - 0.5), tb[3] + 0.6]
    info['hdr_deco_y'] = [db[1] - 0.6, db[3] + 0.6]
    info['hdr_glyphs'] = sorted([c['bbox'] for s in deco for c in s['chars']], key=lambda q: q[0])
    top_limit = max(tb[3], db[3]) + 0.5
    # ---- page-1 basmala + title
    if pno == 0:
        big = [s for s in spans if s['size'] >= 20 and top_limit < s['origin'][1] < 300]
        if not big:
            raise RuntimeError('title not found on page 1')
        tbase = max(s['origin'][1] for s in big)
        # walk down from title baseline until a 3pt blank band
        y = tbase; blank = 0
        while y < tbase + 40:
            r = img[int(y * Z):int((y + 0.25) * Z), :] < INK
            blank = blank + 0.25 if not r.any() else 0
            if blank >= 3: break
            y += 0.25
        tbot = y - blank + 0.25
        t = ink_bbox(img, 0, top_limit, p.rect.width, tbot)
        info['title'] = [t[0] - 2, t[1] - 2, t[2] + 2, tbot + 0.3]
        top_limit = tbot + 0.5
    info['top_limit'] = top_limit
    # ---- footer strip / ornament / logo
    fdeco = [s for s in spans if is_deco(s) and s['origin'][1] > 700]
    orn = [s for s in fdeco if '' in txt(s)]
    ox = (min(s['bbox'][0] for s in orn) - 8, max(s['bbox'][2] for s in orn) + 8) if orn else None
    masks = [list(b['bbox']) for b in rd['blocks'] if b['type'] == 1 and b['bbox'][1] > 600]
    def apply(m):
        img[max(0, int(m[1] * Z) - 2):int(m[3] * Z) + 2, max(0, int(m[0] * Z) - 2):int(m[2] * Z) + 2] = 255
    for m in masks: apply(m)
    strip_top = 800.0
    if fdeco:
        fo = min(s['origin'][1] for s in fdeco)
        xs0 = min(s['bbox'][0] for s in fdeco); xs1 = max(s['bbox'][2] for s in fdeco)
        a = img[int((fo - 9) * Z):int((fo + 6) * Z), int(xs0 * Z):int(xs1 * Z)] < INK
        if ox:
            a[:, int((ox[0] - xs0) * Z):int((ox[1] - xs0) * Z)] = False
        dense = np.where(a.sum(1) > 0.4 * a.shape[1])[0]      # the solid strip, not footnote text
        if len(dense):
            # extend upward while rows stay inked (strip edge), stop at first blank row
            r0 = dense[0]
            while r0 > 0 and a[r0 - 1].sum() > 0.4 * a.shape[1]: r0 -= 1
            strip_top = fo - 9 + r0 / Z
    if ox:
        masks.append([ox[0], strip_top - 25, ox[1], 842]); apply(masks[-1])
    for dr in p.get_drawings():
        r = dr['rect']
        if r.y0 > strip_top - 30 and r.width < 80 and r.height > 5:
            masks.append([r.x0 - 2, r.y0 - 2, r.x1 + 2, r.y1 + 2]); apply(masks[-1])
    info['masks'] = masks
    info['strip_top'] = strip_top
    # ---- footnote separator
    sep = None
    for s in spans:
        t = txt(s)
        if s['origin'][1] > 700 and len(t) >= 10 and t.strip(' _\xa0') == '' and not is_deco(s) and s['size'] >= 10:
            sep = s['bbox'][1] if sep is None else min(sep, s['bbox'][1])
    for dr in p.get_drawings():                 # newer files draw the separator as a vector line
        r = dr['rect']
        if r.y0 > 600 and r.width > 100 and r.height < 2.5 and r.x1 > p.rect.width * 0.75:
            sep = r.y0 if sep is None else min(sep, r.y0)
    bottom = sep if sep else strip_top - 1
    return dict(spans=spans, img=img, info=info, sep=sep, bottom=bottom)


def is_cut(gw, r):
    return (r >= 0.6 and gw >= 1.0) or (gw >= 4.0 and r >= 0.25) or gw >= 8


def extract(doc):
    pages, lines_out, foot = [], [], []
    for pno, p in enumerate(doc):
        A = analyse_page(pno, p)
        pages.append(A['info'])
        spans, img, tl, bottom = A['spans'], A['img'], A['info']['top_limit'], A['bottom']
        body = [s for s in spans if s['size'] >= 10 and tl < s['origin'][1] < bottom and not is_deco(s)]
        ys = sorted(set(round(s['origin'][1], 1) for s in body))
        clusters = []
        for y in ys:
            if clusters and y - clusters[-1][-1] <= 10: clusters[-1].append(y)
            else: clusters.append([y])
        lines = []
        for cl in clusters:
            ss = [s for s in body if cl[0] <= round(s['origin'][1], 1) <= cl[-1]]
            w = {}
            for s in ss:
                if s['size'] >= 12: w[round(s['origin'][1], 1)] = w.get(round(s['origin'][1], 1), 0) + len(s['chars'])
            if not w:
                continue   # stray small glyph (e.g. page number) – not body text
            base = max(w, key=w.get)
            chars = [c for s in ss for c in s['chars']]
            spaces = [c['bbox'] for c in chars if c['c'] in (' ', '\xa0')]
            ink = [c['bbox'] for c in chars if c['c'] not in (' ', '\xa0')]
            if not any(c['c'].strip() and c['c'] not in '\u200f\u200e\u200b\u200c\u200d\ufeff' for c in chars):
                continue   # whitespace-only line
            lines.append(dict(base=base, spaces=spaces, x0=min(b[0] for b in ink), x1=max(b[2] for b in ink),
                              text=''.join(c['c'] for c in chars).strip(),
                              refs=[(c['bbox'], c['c']) for s in ss if 10 < s['size'] < 12 for c in s['chars'] if c['c'].isdigit()]))
        cap = min(bottom - 1, A['info']['strip_top'] - 0.5)
        for i, l in enumerate(lines):
            top = (lines[i - 1]['base'] + l['base']) / 2 if i > 0 else max(l['base'] - 21, tl)
            bot = (lines[i + 1]['base'] + l['base']) / 2 if i + 1 < len(lines) else min(l['base'] + 11, cap)
            l['band'] = [top, bot]
        for li, l in enumerate(lines):
            y0, y1 = int(l['band'][0] * Z), int(l['band'][1] * Z)
            prof = (img[y0:y1] < INK).sum(0) > 0
            cols = np.where(prof)[0]
            if not len(cols):
                raise RuntimeError(f'page {pno+1}: empty line at y={l["base"]}')
            runs = []; start = None
            for x in range(cols[0], cols[-1] + 1):
                if not prof[x]:
                    if start is None: start = x
                elif start is not None:
                    runs.append((start, x)); start = None
            cuts = []
            for a, b in runs:
                if (b - a) / Z < 0.8: continue
                ax, bx = a / Z, b / Z
                best = 0
                for sb in l['spaces']:
                    ov = min(sb[2], bx) - max(sb[0], ax); w_ = sb[2] - sb[0]
                    if w_ > 0 and ov / w_ > best: best = ov / w_
                if is_cut(bx - ax, best): cuts.append((ax, bx))
            segs = []; prev = cols[0] / Z
            for ax, bx in cuts:
                segs.append((prev, ax)); prev = bx
            segs.append((prev, (cols[-1] + 1) / Z))
            pb = lines[li - 1]['base'] if li > 0 else None
            nb = lines[li + 1]['base'] if li + 1 < len(lines) else None
            units = []
            for a, b in segs:
                u = dict(x0=a, x1=b, refs=[c for bb, c in l['refs'] if a <= (bb[0] + bb[2]) / 2 <= b])
                xa, xb = int(a * Z), int(b * Z) + 1
                def cut(lo, hi, default):
                    a_, b_ = int(lo * Z), int(hi * Z)
                    if b_ <= a_: return default
                    rows = (img[a_:b_, xa:xb] < INK).sum(1) == 0
                    best = None; run = None
                    for i, e in enumerate(rows):
                        if e:
                            run = (run[0], i) if run else (i, i)
                            if best is None or run[1] - run[0] > best[1] - best[0]: best = run
                        else: run = None
                    return default if best is None else (a_ + (best[0] + best[1] + 1) / 2) / Z
                t = cut(pb + 4, l['base'] - 12, l['band'][0]) if pb else l['band'][0]
                bt = cut(l['base'] + 3, nb - 12, l['band'][1]) if nb else l['band'][1]
                u['clip_y'] = [t, bt]
                if (img[int(t * Z):int(bt * Z), xa:xb] < INK).any():
                    units.append(u)
            units.sort(key=lambda u: -u['x1'])
            lines_out.append(dict(page=pno, base=l['base'], band=l['band'], x0=l['x0'], x1=l['x1'], units=units, text=l['text']))
        if A['sep']:
            sep = A['sep']
            fs = [s for s in spans if s['size'] < 10.5 and sep < s['origin'][1] < A['info']['strip_top'] + 12 and not is_deco(s) and txt(s).strip()]
            rows = {}
            for s in fs: rows.setdefault(round(s['origin'][1]), []).append(s)
            for n, y in enumerate(sorted(rows), 1):
                ss = rows[y]
                x0 = min(s['bbox'][0] for s in ss); x1 = max(s['bbox'][2] for s in ss)
                foot.append(dict(page=pno, num=str(n), rect=[x0 - 1, y - 7.2, x1 + 1, min(y + 1.8, A['info']['strip_top'] - 0.4)]))
    return dict(pages=pages, lines=lines_out, foot=foot)


# ------------------------------------------------------------------ self-check
MIN_SPECK = 12   # px at Z=8 (~0.19 pt^2); the smallest real dot or haraka is ~30+ px


def significant(mask):
    """Total area of uncovered ink islands big enough to matter.
    Slivers smaller than MIN_SPECK (the clipped edge of a stroke) are ignored."""
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return 0
    if len(ys) > 200000:
        return int(len(ys))
    left = set(zip(ys.tolist(), xs.tolist())); total = 0
    while left:
        stack = [left.pop()]; n = 0
        while stack:
            y, x = stack.pop(); n += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = (y + dy, x + dx)
                    if q in left:
                        left.remove(q); stack.append(q)
        if n >= MIN_SPECK:
            total += n
    return total


def verify(doc, L):
    problems = []
    for pno, p in enumerate(doc):
        img = raster(p) < INK
        for m in L['pages'][pno]['masks']:
            img[max(0, int(m[1] * Z) - 2):int(m[3] * Z) + 2, max(0, int(m[0] * Z) - 2):int(m[2] * Z) + 2] = False
        cov = np.zeros(img.shape, dtype=np.int16)
        ls = [l for l in L['lines'] if l['page'] == pno]
        if not ls: continue
        for l in ls:
            for u in l['units']:
                y0, y1 = u['clip_y']
                cov[int(y0 * Z):int(np.ceil(y1 * Z)), int((u['x0'] - 0.45) * Z):int(np.ceil((u['x1'] + 0.45) * Z))] += 1
        region = np.zeros(img.shape, bool)
        region[int(ls[0]['band'][0] * Z):int(ls[-1]['band'][1] * Z), :] = True
        miss = significant(img & region & (cov == 0)); dbl = int((img & (cov > 1)).sum())
        if miss or dbl:
            problems.append(f'page {pno+1}: uncovered={miss} double={dbl}')
    return problems


# ------------------------------------------------------------------ layout
def layout(L, S):
    PITCH, PGAP, GAP0, FS = 30 * S, 5 * S, 4.6 * S, 1.2
    R = max(l['x1'] for l in L['lines']); Lm = min(l['x0'] for l in L['lines'])
    mid = (R + Lm) / 2
    paras = []; prev = None
    TERMINAL = set('.:!؟?»"*،؛)')
    def ended(t):                       # does the line's sentence end here? (text may come out in visual order)
        t = (t or '').strip()
        return not t or t[-1] in TERMINAL or t[0] in TERMINAL
    for l in L['lines']:
        # a short centred line that finishes the previous, unfinished sentence (e.g. "البرُّ الكريم.")
        # continues that paragraph instead of starting a new one
        tail = (prev is not None and prev['x0'] <= Lm + 25 and not ended(prev.get('text'))
                and l['x1'] < R - 30 and l['x0'] > Lm + 30 and '*' not in (l.get('text') or ''))
        if not tail and (prev is None or l['x1'] < R - 8 or prev['x0'] > Lm + 25):
            paras.append(dict(lines=[], indent=(R - l['x1']) * S if R - 23 < l['x1'] < R - 8 else 0))
        paras[-1]['lines'].append(l); prev = l
        if tail: paras[-1]['joined'] = True
    for p in paras:
        last = p['lines'][-1]; c = (last['x0'] + last['x1']) / 2
        p['center'] = (not p.get('joined')) and last['x0'] > Lm + 65 and abs(c - mid) < 15 and last['x1'] < R - 30
        p['units'] = [dict(u, page=l['page'], base=l['base']) for l in p['lines'] for u in l['units']]
    out = []
    for pi, p in enumerate(paras):
        us = p['units']; i = 0; first = True
        while i < len(us):
            avail = CW - (p['indent'] if first else 0)
            line = [us[i]]; w = (us[i]['x1'] - us[i]['x0']) * S; i += 1
            while i < len(us) and w + GAP0 + (us[i]['x1'] - us[i]['x0']) * S <= avail:
                w += GAP0 + (us[i]['x1'] - us[i]['x0']) * S; line.append(us[i]); i += 1
            out.append(dict(units=line, avail=avail, first=first, last=i >= len(us), center=p['center'] and i >= len(us)))
            first = False
    t = L['pages'][0]['title']
    FH = 9 * FS
    pages = []; cur = []; pagerefs = set()
    y = MT + (t[3] - t[1]) * 0.78 + 8
    for k, ln in enumerate(out):
        add = PGAP if ln['first'] and k > 0 else 0
        r = {(u['page'], n) for u in ln['units'] for n in u['refs']}
        allr = pagerefs | r
        nums = [n for _, n in allr]
        fh = (len(allr) * FH + 8) if allr else 0
        if (y + add + PITCH > A5H - MB - fh or len(nums) != len(set(nums))) and cur:
            pages.append((cur, pagerefs)); cur = []; pagerefs = set(); y = MT; add = 0
        y += add + PITCH; ln['y'] = y - PITCH * 0.38; cur.append(ln); pagerefs |= r
    pages.append((cur, pagerefs))
    return pages, out, dict(GAP0=GAP0, FS=FS, FH=FH)


def render(src, L, pages, P, S, outpath):
    doc = fitz.open()
    fn = {(f['page'], f['num']): f for f in L['foot']}
    font = fitz.Font(fontfile=FONT)
    HS = 0.92
    for pn, (lines, refs) in enumerate(pages):
        pg = doc.new_page(width=A5W, height=A5H)
        sp = 0 if pn % 2 == 0 else 1
        hi = L['pages'][sp]
        tr = fitz.Rect(hi['hdr_text'])
        pg.show_pdf_page(fitz.Rect(ML, HT, ML + tr.width * HS, HT + tr.height * HS), src, sp, clip=tr)
        dlen = (A5W - MR) - (ML + tr.width * HS + 3)
        gl = hi['hdr_glyphs']; xr_ = gl[-1][2]; xl = xr_
        for g in reversed(gl):
            if (xr_ - g[0]) * HS <= dlen: xl = g[0]
            else: break
        dy = hi['hdr_deco_y']
        dr = fitz.Rect(xl - 0.1, dy[0], xr_ + 0.2, dy[1])
        yoff = (dr.y0 - tr.y0) * HS
        pg.show_pdf_page(fitz.Rect(A5W - MR - dr.width * HS, HT + yoff, A5W - MR, HT + yoff + dr.height * HS), src, sp, clip=dr)
        if pn == 0:
            r = fitz.Rect(L['pages'][0]['title']); s2 = 0.78
            x = (A5W - r.width * s2) / 2
            pg.show_pdf_page(fitz.Rect(x, MT, x + r.width * s2, MT + r.height * s2), src, 0, clip=r)
        for ln in lines:
            us = ln['units']; n = len(us); widths = [(u['x1'] - u['x0']) * S for u in us]
            if ln['last'] or n == 1:
                gaps = [min(max((a['x0'] - b['x1']) * S, P['GAP0']), 2.2 * P['GAP0'])
                        if a['page'] == b['page'] and a['base'] == b['base'] else P['GAP0'] for a, b in zip(us, us[1:])]
            else:
                gaps = [(ln['avail'] - sum(widths)) / (n - 1)] * (n - 1)
            tot = sum(widths) + sum(gaps)
            xr = A5W / 2 + tot / 2 if ln['center'] else A5W - MR - ((CW - ln['avail']) if ln['first'] else 0)
            for k, (u, wd) in enumerate(zip(us, widths)):
                pad = 0.45; cy = u['clip_y']
                top = ln['y'] - (u['base'] - cy[0]) * S
                pg.show_pdf_page(fitz.Rect(xr - wd - pad * S, top, xr + pad * S, top + (cy[1] - cy[0]) * S),
                                 src, u['page'], clip=fitz.Rect(u['x0'] - pad, cy[0], u['x1'] + pad, cy[1]),
                                 keep_proportion=False)
                xr -= wd + (gaps[k] if k < len(gaps) else 0)
        if refs:
            fl = sorted(refs, key=lambda t: (t[0], int(t[1])))
            yb = A5H - MB - len(fl) * P['FH']
            pg.draw_line((A5W - MR - 90, yb - 4), (A5W - MR, yb - 4), color=(0, 0, 0), width=0.5)
            for i, key in enumerate(fl):
                if key not in fn: continue
                r = fitz.Rect(fn[key]['rect']); yy = yb + i * P['FH']
                pg.show_pdf_page(fitz.Rect(A5W - MR - r.width * P['FS'], yy, A5W - MR, yy + r.height * P['FS']), src, key[0], clip=r)
        num = ''.join(AD[int(c)] for c in str(pn + 1))
        pg.insert_text((A5W / 2 - font.text_length(num, 11) / 2, A5H - 16), num, fontsize=11, fontname='fs', fontfile=FONT)
    doc.save(outpath, garbage=4, deflate=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src'); ap.add_argument('out')
    ap.add_argument('--max-pages', type=int, default=8)
    ap.add_argument('--json', help='write a result summary here')
    a = ap.parse_args()
    src = fitz.open(a.src)
    L = extract(src)
    problems = verify(src, L)
    chosen = None
    for i in range(115, 89, -1):
        S = i / 100
        pages, out, P = layout(L, S)
        if len(pages) <= a.max_pages:
            chosen = (S, pages, out, P); break
    if not chosen:
        S = 0.9; pages, out, P = layout(L, S); chosen = (S, pages, out, P)
        problems.append(f'does not fit in {a.max_pages} pages even at 90% ({len(pages)} pages)')
    S, pages, out, P = chosen
    fkeys = {(f['page'], f['num']) for f in L['foot']}
    refkeys = {(l['page'], n) for l in L['lines'] for u in l['units'] for n in u['refs']}
    if refkeys - fkeys:
        problems.append('footnote missing for reference(s): ' + ', '.join(f'p{p+1}#{n}' for p, n in sorted(refkeys - fkeys)))
    if fkeys - refkeys:
        problems.append('footnote without reference: ' + ', '.join(f'p{p+1}#{n}' for p, n in sorted(fkeys - refkeys)))
    placed = [(u['page'], u['base'], u['x0']) for ln in out for u in ln['units']]
    srcorder = [(l['page'], l['base'], u['x0']) for l in L['lines'] for u in l['units']]
    if placed != srcorder:
        problems.append('word order mismatch')
    render(src, L, pages, P, S, a.out)
    res = dict(ok=not problems, scale=S, font_pt=round(17.2 * S, 1), pages=len(pages), words=len(placed), problems=problems)
    if a.json: json.dump(res, open(a.json, 'w'), ensure_ascii=False)
    print(json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res['ok'] else 2)


if __name__ == '__main__':
    main()
