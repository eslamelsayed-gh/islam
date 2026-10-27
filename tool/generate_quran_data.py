#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
مولّد بيانات القرآن الكريم — صارم: إما مصحف كامل مُتحقَّق منه، وإما فشل بلا أي ملف.

المصدر (api.quran.com v4):
  • الآيات:  text_uthmani (الرسم العثماني، رواية حفص) + رقم الصفحة + رقم الجزء
  • التفسير: تفسير السعدي (resource_id = 91)

المخرجات (تُكتب فقط بعد نجاح كل الفحوص):
  • lib/data/quran_texts.dart      ← kQuranVerses (6236 آية)
  • assets/data/tafsir_saadi.json  ← {"2:255": "نص التفسير", ...}

الفحوص الإلزامية (أي إخفاق = خروج برمز 1 وعدم كتابة أي ملف):
  1. 114 سورة؛ عدد آيات كل سورة = المرجع المضمَّن في هذا الملف = ما يعلنه الخادم.
  2. مجموع الآيات = 6236 بالضبط.
  3. تسلسل الآيات 1..n دون ثغرات أو تكرار، ومفتاح كل آية = «سورة:آية».
  4. لا نص فارغ؛ لا أحرف غير عربية؛ لا U+FFFD؛ لا وسوم HTML؛ يبدأ بحرف لا بعلامة تشكيل.
  5. الصفحات 1..604 والأجزاء 1..30 غير متناقصة، وأول صفحة لكل سورة = ما يعلنه الخادم.
  6. التفسير: لكل آية نص غير فارغ (الحد المسموح بالنقص = --max-missing-tafsir، الافتراضي 0).
  7. بعد الكتابة: إعادة قراءة الملفين من القرص ومطابقتهما حرفياً للذاكرة.
  8. (اختياري) بصمة SHA-256 لنص المصحف: إن وُجد tool/quran_text.sha256 تُقارَن به.

الاستخدام:
  python3 tool/generate_quran_data.py            # توليد + تحقق
  python3 tool/generate_quran_data.py --pin      # + حفظ بصمة النص في tool/quran_text.sha256
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = os.environ.get('QURAN_API_BASE', 'https://api.quran.com/api/v4').rstrip('/')
OUT_DART = ROOT / 'lib' / 'data' / 'quran_texts.dart'
OUT_TAFSIR = ROOT / 'assets' / 'data' / 'tafsir_saadi.json'
PIN_FILE = ROOT / 'tool' / 'quran_text.sha256'

TAFSIR_ID = 91            # تفسير السعدي
PER_PAGE = 50             # الحد الأقصى المسموح به في الـAPI
MAX_PAGES = 30            # حارس ضد الحلقات اللانهائية (أطول سورة = 6 صفحات)
RETRIES = 6
TOTAL_VERSES = 6236
TOTAL_PAGES = 604
TOTAL_JUZ = 30

# عدد آيات كل سورة (رواية حفص عن عاصم — العدّ الكوفي) — مرجع مستقل عن الـAPI.
EXPECTED_AYAH_COUNTS = (
    7, 286, 200, 176, 120, 165, 206, 75, 129, 109, 123, 111, 43, 52, 99, 128, 111, 110,
    98, 135, 112, 78, 118, 64, 77, 227, 93, 88, 69, 60, 34, 30, 73, 54, 45, 83, 182, 88,
    75, 85, 54, 53, 89, 59, 37, 35, 38, 29, 18, 45, 60, 49, 62, 55, 78, 96, 29, 22, 24,
    13, 14, 11, 11, 18, 12, 12, 30, 52, 52, 44, 28, 28, 20, 56, 40, 31, 50, 40, 46, 42,
    29, 19, 36, 25, 22, 17, 19, 26, 30, 20, 15, 21, 11, 8, 8, 19, 5, 8, 8, 11, 11, 8, 3,
    9, 5, 4, 7, 3, 6, 3, 5, 4, 5, 6,
)
assert len(EXPECTED_AYAH_COUNTS) == 114 and sum(EXPECTED_AYAH_COUNTS) == TOTAL_VERSES, \
    'خطأ داخلي: جدول الأعداد المرجعي لا يساوي 114 سورة / 6236 آية'

# الأحرف المسموحة في نص الآية: كتل الحروف العربية + المسافة فقط.
ALLOWED_TEXT = re.compile(
    r'^[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF ]+$')
BASE_LETTER = re.compile(r'[\u0621-\u063A\u0641-\u064A\u0671]')
HTML_TAG = re.compile(r'</?[A-Za-z][^>]*>')


class QuranDataError(Exception):
    """خطأ يوقف التوليد."""


class NotFound(QuranDataError):
    """404 من الخادم (لا تُعاد المحاولة)."""


# ───────────────────────────── الشبكة ─────────────────────────────

def http_get_json(path):
    url = API + path
    last = None
    for attempt in range(1, RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': 'islam-app-data-generator/2.0',
                'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise NotFound(f'HTTP {e.code} لـ {url}') from e
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError,
                json.JSONDecodeError, UnicodeDecodeError) as e:
            last = e
        if attempt < RETRIES:
            time.sleep(min(2 * attempt, 20))
    raise QuranDataError(f'فشل الاتصال بعد {RETRIES} محاولات: {url}\n  السبب: {last}')


def fetch_paginated(path, list_key, extra=None):
    """يجلب كل الصفحات. يعتمد pagination.next_page، ويحمي من الحلقات اللانهائية
    ومن خادم يتجاهل معامل page. يعيد (الصفوف، total_records أو None)."""
    rows, seen, page, total = [], set(), 1, None
    for _ in range(MAX_PAGES):
        q = dict(extra or {})
        q.update(per_page=PER_PAGE, page=page)
        d = http_get_json(f'{path}?{urllib.parse.urlencode(q)}')
        batch = d.get(list_key)
        if not isinstance(batch, list):
            raise QuranDataError(f'استجابة غير متوقعة من {path}: الحقل «{list_key}» غير موجود')
        pg = d.get('pagination')
        if isinstance(pg, dict) and pg.get('total_records') is not None:
            total = int(pg['total_records'])
        fresh = 0
        for r in batch:
            k = r.get('verse_key')
            if k is None or k in seen:
                continue
            seen.add(k)
            rows.append(r)
            fresh += 1
        if fresh == 0:
            break                                   # صفحة بلا جديد → انتهينا
        nxt = pg.get('next_page') if isinstance(pg, dict) else None
        if nxt:
            if int(nxt) <= page:
                raise QuranDataError(f'ترقيم صفحات غير منطقي في {path}: next_page={nxt}')
            page = int(nxt)
        elif pg is None and len(batch) >= PER_PAGE:
            page += 1                               # لا معلومات ترقيم: جرّب التالية
        else:
            break
    else:
        raise QuranDataError(f'تجاوز {MAX_PAGES} صفحة في {path} — سلوك ترقيم غير متوقع')
    return rows, total


# ───────────────────────────── التحقق ─────────────────────────────

def text_problems(t):
    """قائمة مشكلات نص آية واحدة (فارغة = سليم)."""
    if not isinstance(t, str) or not t:
        return ['نص فارغ']
    out = []
    if t != t.strip():
        out.append('مسافات زائدة في الطرفين')
    if '  ' in t:
        out.append('مسافتان متتاليتان')
    if '\ufffd' in t:
        out.append('حرف الاستبدال U+FFFD (ترميز فاسد)')
    if HTML_TAG.search(t):
        out.append('وسوم HTML داخل النص')
    if not ALLOWED_TEXT.match(t):
        bad = sorted({c for c in t if not ALLOWED_TEXT.match(c)})
        out.append('أحرف غير عربية: ' + ' '.join(f'U+{ord(c):04X}' for c in bad[:8]))
    if not BASE_LETTER.search(t):
        out.append('لا يحوي حرفاً عربياً أساسياً')
    elif unicodedata.category(t[0]).startswith('M'):
        out.append('يبدأ بعلامة تشكيل لا بحرف')
    return out


def validate_verses(verses, chapter_meta=None):
    """verses: {(surah, ayah): (page, juz, text)} — يعيد قائمة أخطاء."""
    errs = []
    if len(verses) != TOTAL_VERSES:
        errs.append(f'عدد الآيات {len(verses)} ≠ {TOTAL_VERSES}')
    by_surah = {}
    for (s, a) in verses:
        by_surah.setdefault(s, []).append(a)
    for s in by_surah:
        if not 1 <= s <= 114:
            errs.append(f'رقم سورة غير صالح: {s}')
    for s in range(1, 115):
        want = EXPECTED_AYAH_COUNTS[s - 1]
        got = sorted(by_surah.get(s, []))
        if got != list(range(1, want + 1)):
            have = set(got)
            miss = [a for a in range(1, want + 1) if a not in have]
            extra = [a for a in got if a < 1 or a > want]
            errs.append(f'سورة {s}: {len(got)} آية من {want} — ناقص {miss[:12]}'
                        f'{"…" if len(miss) > 12 else ""} زائد {extra[:12]}')

    prev_page, prev_juz = 0, 0
    juz_seen = set()
    for key in sorted(verses):
        page, juz, text = verses[key]
        for p in text_problems(text):
            errs.append(f'{key[0]}:{key[1]} — {p}')
        if not (isinstance(page, int) and 1 <= page <= TOTAL_PAGES):
            errs.append(f'{key[0]}:{key[1]} — رقم صفحة غير صالح: {page}')
        elif page < prev_page:
            errs.append(f'{key[0]}:{key[1]} — الصفحة {page} أقل من السابقة {prev_page}')
        if not (isinstance(juz, int) and 1 <= juz <= TOTAL_JUZ):
            errs.append(f'{key[0]}:{key[1]} — رقم جزء غير صالح: {juz}')
        elif juz < prev_juz:
            errs.append(f'{key[0]}:{key[1]} — الجزء {juz} أقل من السابق {prev_juz}')
        if isinstance(page, int):
            prev_page = max(prev_page, page)
        if isinstance(juz, int):
            prev_juz = max(prev_juz, juz)
            juz_seen.add(juz)
    if verses:
        first, last = min(verses), max(verses)
        if first != (1, 1):
            errs.append(f'أول آية {first} ≠ (1, 1)')
        if last != (114, 6):
            errs.append(f'آخر آية {last} ≠ (114, 6)')
        if verses[last][0] != TOTAL_PAGES:
            errs.append(f'آخر آية ليست في الصفحة {TOTAL_PAGES}')
        if verses[first][0] != 1:
            errs.append('أول آية ليست في الصفحة 1')
    if juz_seen != set(range(1, TOTAL_JUZ + 1)):
        errs.append(f'أجزاء ناقصة: {sorted(set(range(1, TOTAL_JUZ + 1)) - juz_seen)}')

    if chapter_meta:
        for s, meta in chapter_meta.items():
            if meta.get('verses_count') != EXPECTED_AYAH_COUNTS[s - 1]:
                errs.append(f'سورة {s}: الخادم يعلن {meta.get("verses_count")} آية '
                            f'والمرجع {EXPECTED_AYAH_COUNTS[s - 1]}')
            pages = meta.get('pages')
            if pages and (s, 1) in verses and verses[(s, 1)][0] != pages[0]:
                errs.append(f'سورة {s}: أول صفحة {verses[(s, 1)][0]} ≠ المعلنة {pages[0]}')
    return errs


def clean_tafsir(raw):
    s = raw or ''
    s = re.sub(r'<sup[^>]*>.*?</sup>', '', s, flags=re.S | re.I)
    s = re.sub(r'<\s*br\s*/?\s*>', '\n', s, flags=re.I)
    s = re.sub(r'</\s*(p|div|h[1-6]|li)\s*>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]+>', '', s)
    s = html.unescape(s).replace('\r', '').replace('\u00a0', ' ')
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r' *\n *', '\n', s)
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()


def tafsir_problems(t):
    if not t:
        return ['فارغ']
    out = []
    if '\ufffd' in t:
        out.append('U+FFFD')
    if HTML_TAG.search(t):
        out.append('وسوم HTML')
    if not BASE_LETTER.search(t):
        out.append('بلا حروف عربية')
    return out


# ───────────────────────────── الجلب ─────────────────────────────

def fetch_chapters():
    d = http_get_json('/chapters')
    chapters = d.get('chapters')
    if not isinstance(chapters, list) or len(chapters) != 114:
        n = len(chapters) if isinstance(chapters, list) else '؟'
        raise QuranDataError(f'/chapters أعاد {n} سورة ≠ 114')
    meta = {c['id']: c for c in chapters}
    if sorted(meta) != list(range(1, 115)):
        raise QuranDataError('أرقام السور من /chapters ليست 1..114')
    return meta


def fetch_verses():
    verses = {}
    for cid in range(1, 115):
        rows, total = fetch_paginated(
            f'/verses/by_chapter/{cid}', 'verses',
            {'fields': 'text_uthmani,page_number,juz_number'})
        want = EXPECTED_AYAH_COUNTS[cid - 1]
        if total is not None and total != want:
            raise QuranDataError(f'سورة {cid}: الخادم يعلن total_records={total} ≠ {want}')
        if len(rows) != want:
            raise QuranDataError(f'سورة {cid}: جُلبت {len(rows)} آية من {want}')
        for v in rows:
            n = v.get('verse_number')
            if v.get('verse_key') != f'{cid}:{n}':
                raise QuranDataError(f'مفتاح غير متسق في سورة {cid}: {v.get("verse_key")} / {n}')
            verses[(cid, int(n))] = (v.get('page_number'), v.get('juz_number'),
                                     (v.get('text_uthmani') or '').strip())
        print(f'  سورة {cid:>3} ✓ آيات: {len(rows):>3}/{want}')
    return verses


TAFSIR_ROUTES = (
    ('/tafsirs/{rid}/by_chapter/{cid}', {}),
    ('/quran/tafsirs/{rid}', {'chapter_number': '{cid}'}),
)


def fetch_tafsir(verses):
    tafsir, route_ok = {}, None
    for cid in range(1, 115):
        rows = None
        for route in ([route_ok] if route_ok else TAFSIR_ROUTES):
            path, extra = route
            try:
                rows, _ = fetch_paginated(
                    path.format(rid=TAFSIR_ID, cid=cid), 'tafsirs',
                    {k: v.format(cid=cid) for k, v in extra.items()})
                route_ok = route
                break
            except NotFound:
                continue
        if rows is None:
            raise QuranDataError(f'تعذّر جلب تفسير السعدي لسورة {cid} (مسار غير موجود)')
        for r in rows:
            t = clean_tafsir(r.get('text'))
            if t:
                tafsir[r['verse_key']] = t
        got = sum(1 for k in tafsir if k.startswith(f'{cid}:'))
        print(f'  تفسير سورة {cid:>3} ✓ {got}/{EXPECTED_AYAH_COUNTS[cid - 1]}')

    missing = [f'{s}:{a}' for (s, a) in sorted(verses) if f'{s}:{a}' not in tafsir]
    if missing and len(missing) <= 200:
        print(f'  محاولة سدّ {len(missing)} نقصاً عبر by_ayah …')
        for k in missing:
            try:
                d = http_get_json(f'/tafsirs/{TAFSIR_ID}/by_ayah/{k}')
                t = clean_tafsir((d.get('tafsir') or {}).get('text'))
                if t:
                    tafsir[k] = t
            except NotFound:
                pass
    return tafsir


# ───────────────────────────── الكتابة ─────────────────────────────

def dq(s):
    return s.replace('\\', '\\\\').replace("'", "\\'").replace('$', '\\$')


def canonical_hash(verses):
    canon = '\n'.join(f'{s}:{a}|{verses[(s, a)][2]}' for (s, a) in sorted(verses))
    return hashlib.sha256(canon.encode('utf-8')).hexdigest()


def render_dart(verses):
    L = ['// ⚠️ ملف مولَّد آلياً بواسطة tool/generate_quran_data.py — لا تعدّله يدوياً.',
         '// المصدر: api.quran.com (text_uthmani — الرسم العثماني، رواية حفص).',
         '// يُتحقق منه في كل بناء عبر test/quran_integrity_test.dart.', '',
         'class QuranVerse {',
         '  final int surah, ayah, page, juz;',
         '  final String text;',
         '  const QuranVerse(this.surah, this.ayah, this.page, this.juz, this.text);',
         "  String get key => '$surah:$ayah';",
         '}', '',
         f'const int kQuranVerseCount = {len(verses)};', '',
         'const kQuranVerses = <QuranVerse>[']
    for (s, a) in sorted(verses):
        p, j, t = verses[(s, a)]
        L.append(f"  QuranVerse({s}, {a}, {p}, {j}, '{dq(t)}'),")
    L += ['];', '']
    return '\n'.join(L)


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_bytes(text.encode('utf-8'))
    os.replace(tmp, path)


DART_ROW = re.compile(r"^  QuranVerse\((\d+), (\d+), (\d+), (\d+), '((?:[^'\\]|\\.)*)'\),$")


def verify_written(verses, tafsir):
    """يعيد قراءة الملفين من القرص ويطابقهما حرفياً مع الذاكرة."""
    raw = OUT_DART.read_bytes()
    if raw.startswith(b'\xef\xbb\xbf'):
        raise QuranDataError('الملف المولَّد يبدأ بـ BOM')
    back = {}
    for line in raw.decode('utf-8').split('\n'):
        m = DART_ROW.match(line)
        if m:
            s, a, p, j, t = m.groups()
            back[(int(s), int(a))] = (int(p), int(j), re.sub(r'\\(.)', r'\1', t))
    if back != verses:
        diff = [k for k in verses if back.get(k) != verses[k]][:5]
        raise QuranDataError(f'الملف المكتوب لا يطابق الذاكرة. أمثلة: {diff}')
    t_back = json.loads(OUT_TAFSIR.read_bytes().decode('utf-8'))
    if t_back != tafsir:
        raise QuranDataError('ملف التفسير المكتوب لا يطابق الذاكرة')


def read_pin():
    if not PIN_FILE.exists():
        return None
    for line in PIN_FILE.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            return line.split()[0].lower()
    return None


def verse_sort_key(k):
    return tuple(map(int, k.split(':')))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument('--max-missing-tafsir', type=int,
                    default=int(os.environ.get('TAFSIR_MAX_MISSING', '0')),
                    help='أقصى عدد آيات يُسمح بنقص تفسيرها (الافتراضي 0)')
    ap.add_argument('--pin', action='store_true',
                    help='احفظ بصمة نص المصحف في tool/quran_text.sha256')
    args = ap.parse_args()

    print(f'المصدر: {API}')
    print('① فهرس السور …')
    meta = fetch_chapters()
    print('② الآيات …')
    verses = fetch_verses()

    errs = validate_verses(verses, meta)
    if errs:
        raise QuranDataError(f'فشل التحقق من الآيات ({len(errs)} خطأ):\n  - '
                             + '\n  - '.join(errs[:60]))
    digest = canonical_hash(verses)
    pinned = read_pin()
    if pinned and pinned != digest:
        raise QuranDataError(
            'بصمة نص المصحف لا تطابق المثبّتة في tool/quran_text.sha256\n'
            f'  المثبّتة: {pinned}\n  الحالية : {digest}\n'
            '  إن كان التغيير مقصوداً (تصحيح من المصدر) فراجعه ثم حدّث الملف أو احذفه.')
    print(f'✓ الآيات: {len(verses)} — 114 سورة — بصمة SHA-256: {digest}')

    print('③ تفسير السعدي …')
    tafsir = fetch_tafsir(verses)
    keys = {f'{s}:{a}' for (s, a) in verses}
    stray = sorted(set(tafsir) - keys, key=str)
    if stray:
        raise QuranDataError(f'مفاتيح تفسير لا تقابل آيات: {stray[:10]}')
    bad = [f'{k}: {", ".join(tafsir_problems(t))}'
           for k, t in tafsir.items() if tafsir_problems(t)]
    if bad:
        raise QuranDataError('نصوص تفسير غير سليمة:\n  - ' + '\n  - '.join(bad[:30]))
    missing = sorted(keys - set(tafsir), key=verse_sort_key)
    if len(missing) > args.max_missing_tafsir:
        raise QuranDataError(
            f'تفسير ناقص لـ {len(missing)} آية (المسموح {args.max_missing_tafsir}). '
            f'أمثلة: {missing[:15]}')
    if missing:
        print(f'⚠ تفسير غير متوفر من المصدر لـ {len(missing)} آية (ضمن الحد المسموح)')
    print(f'✓ التفسير: {len(tafsir)}/{len(keys)}')

    # كل الفحوص نجحت ← اكتب
    atomic_write(OUT_DART, render_dart(verses))
    ordered = {k: tafsir[k] for k in sorted(tafsir, key=verse_sort_key)}
    atomic_write(OUT_TAFSIR, json.dumps(ordered, ensure_ascii=False, indent=0) + '\n')
    verify_written(verses, ordered)
    if args.pin:
        atomic_write(PIN_FILE, f'# SHA-256 لنص المصحف (آيات 1:1 → 114:6)\n{digest}\n')
        print(f'✓ حُفظت البصمة في {PIN_FILE.relative_to(ROOT)}')

    summary = (f'### ✅ بيانات القرآن مُتحقَّق منها\n'
               f'- الآيات: **{len(verses)}** في **114** سورة\n'
               f'- تفسير السعدي: **{len(ordered)}** آية (ناقص: {len(missing)})\n'
               f'- بصمة النص SHA-256: `{digest}`\n')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as f:
            f.write(summary + '\n')
    print(f'✅ اكتمل: {len(verses)} آية + {len(ordered)} تفسيراً ← '
          f'{OUT_DART.name}, {OUT_TAFSIR.name}')


if __name__ == '__main__':
    try:
        main()
    except QuranDataError as e:
        print(f'::error::{str(e).splitlines()[0]}')
        print(f'✗ {e}', file=sys.stderr)
        sys.exit(1)
