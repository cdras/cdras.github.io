#!/usr/bin/env python3
"""
CDRA release tool — the ONLY sanctioned way to version and package the site.

    python scripts/release.py check                         validate the project
    python scripts/release.py sync                          write VERSION into every page
    python scripts/release.py sitemap                       regenerate sitemap.xml + robots.txt (generated, don't edit by hand)
    python scripts/release.py bump patch|minor|major --note "what changed"
    python scripts/release.py zip                           check + build  dist/CDRA vX.X.X.zip
    python scripts/release.py release patch|minor|major --note "..."   bump + check + zip

HARD RULE: every archive is named exactly  "CDRA vX.X.X.zip"  (capital CDRA, one space,
lowercase v, three numbers). This script refuses to produce any other name.
"""
import argparse, datetime, fnmatch, json, pathlib, re, sys, urllib.parse, zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_pages  # страницы генерируются из src/page.html + src/pages.json

ROOT = pathlib.Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / 'VERSION'
CHANGELOG = ROOT / 'CHANGELOG.md'
SITEMAP = ROOT / 'sitemap.xml'
DIST = ROOT / 'dist'
SEMVER = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
ZIP_NAME = re.compile(r'^CDRA v\d+\.\d+\.\d+\.zip$')
REQUIRED_SKILLS = ['apple-design', 'apple-hig-review', 'claude-liquid-glass', 'unslop']
TILT_TAG = '<script src="js/tilt.js" defer>'
TILT_FILE = 'js/tilt.js'
SHARE_TAG = '<script src="js/share.js" defer>'   # v1.14.15 (owner): the share window on the award pages
SHARE_FILE = 'js/share.js'
REQUIRED_FILES = ['VERSION', 'css/style.css', 'css/embed.css', 'src/embed.html', 'src/embed-guide.html', 'scripts/measure_embed.py', 'js/tilt.js', 'js/share.js', 'index.html', 'src/page.html', 'src/pages.json', 'scripts/build_pages.py']
# В .gitignore: в чистом клоне репозитория их может не быть — тогда только предупреждение
LOCAL_ONLY = ['AGENTS.md', 'CLAUDE.md', 'CHANGELOG.md']
BASE_URL = 'https://cdra.settwor.com.pl/'
EXTRA_PAGES = ['404.html', 'PRIVACY-POLICY.html', 'EMBED.html']   # несут версию, но не попадают в sitemap (noindex)
EXCLUDE = ['dist', '.git', '__pycache__', '*.pyc', '*.zip', '.DS_Store', 'Thumbs.db']


def read_version():
    v = VERSION_FILE.read_text(encoding='utf-8').strip()
    if not SEMVER.match(v):
        sys.exit(f'VERSION must look like 1.2.3, got {v!r}')
    return v


def archive_name(version):
    name = f'CDRA v{version}.zip'
    assert ZIP_NAME.match(name), name
    return name


def site_pages():
    """Root-level pages that carry the visible version (the ones with .screen sections)."""
    return [p for p in sorted(ROOT.glob('*.html')) if 'class="screen' in p.read_text(encoding='utf-8')]


def versioned_pages():
    return site_pages() + [ROOT / n for n in EXTRA_PAGES if (ROOT / n).exists()]


def sync(version):
    rebuilt = build_pages.build()   # index.html + 4 награды из шаблона, сразу с актуальной версией
    n = len(rebuilt)
    for p in versioned_pages():
        t = p.read_text(encoding='utf-8')
        o = t
        t = re.sub(r'(<html[^>]*\bdata-version=")[^"]*(")', rf'\g<1>{version}\2', t)
        t = re.sub(r'(<meta name="cdra-version" content=")[^"]*(")', rf'\g<1>{version}\2', t)
        t = re.sub(r'(<span data-cdra-version>)[^<]*(</span>)', rf'\g<1>v{version}\2', t)
        if t != o:
            p.write_text(t, encoding='utf-8', newline='\n'); n += 1
    print(f'sync: version {version} written to {len(versioned_pages())} pages ({n} changed)')
    build_redirects()   # after the pages: redirect pages may have changed


REDIRECTS = ROOT / '_redirects'


def redirects_text():
    """_redirects (v1.16.48): the host answers /X.html with a temporary redirect, these rules answer with a permanent one (301).
    A redirect page (meta refresh) is sent straight to its target, from both of its addresses. Generated, never edited by hand."""
    rules = []
    for p in sorted(ROOT.glob('*.html'), key=lambda q: q.name) + sorted((ROOT / 'embed').glob('*.html'), key=lambda q: q.name):
        rel = p.relative_to(ROOT).as_posix()
        if p.name == '404.html' or p.name.startswith('google'): continue
        if rel == 'index.html':
            rules.append(('/index.html', '/')); continue
        m = re.search(r'<meta http-equiv="refresh" content="0;\s*url=([^"]+)"', p.read_text(encoding='utf-8'))
        if m:
            target = '/' + m.group(1).lstrip('/')
            if target.endswith('.html'): target = target[:-5]
            rules.append(('/' + build_pages.public_url(rel), target))
        else:
            target = '/' + build_pages.public_url(rel)
        rules.append(('/' + build_pages.url_quote(rel), target))
    return ''.join(f'{a} {b} 301\n' for a, b in rules)


def build_redirects():
    text = redirects_text()
    REDIRECTS.write_text(text, encoding='utf-8', newline='\n')
    print(f'_redirects: {text.count(chr(10))} permanent rules')


def build_sitemap(date=None):
    """sitemap.xml is GENERATED: root + every award page + their images. Never edit by hand."""
    date = date or datetime.date.today().isoformat()
    if SITEMAP.exists() and not date:
        pass
    old = {}
    if SITEMAP.exists():
        for loc, lm in re.findall(r'<loc>([^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>', SITEMAP.read_text(encoding='utf-8')):
            old[loc] = lm
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">']
    pages = [('index.html', BASE_URL)] + [(p.name, BASE_URL + build_pages.public_url(p.name)) for p in site_pages() if p.name != 'index.html']
    for fname, loc in pages:
        t = (ROOT / fname).read_text(encoding='utf-8')
        imgs = []
        for src in re.findall(r'<img[^>]*\bsrc="(images/[^"]+\.(?:png|jpe?g|webp))"', t):
            u = BASE_URL + urllib.parse.quote(src)
            if u not in imgs: imgs.append(u)
        out.append('  <url>')
        out.append(f'    <loc>{loc}</loc>')
        out.append(f'    <lastmod>{old.get(loc, date) if date == "keep" else date}</lastmod>')
        for u in imgs: out.append(f'    <image:image><image:loc>{u}</image:loc></image:image>')
        out.append('  </url>')
    out.append('</urlset>')
    SITEMAP.write_text('\n'.join(out) + '\n', encoding='utf-8', newline='\n')
    (ROOT / 'robots.txt').write_text(f'User-agent: *\nAllow: /\nDisallow: /cdn-cgi/\n\nSitemap: {BASE_URL}sitemap.xml\n', encoding='utf-8', newline='\n')
    print(f'sitemap: {len(pages)} URLs + robots.txt')


def check(version):
    errs = []
    for f in REQUIRED_FILES:
        if not (ROOT / f).exists(): errs.append(f'missing file: {f}')
    for f in LOCAL_ONLY:
        if not (ROOT / f).exists(): print(f'warning: {f} not found (git-ignored, local only)')
    for s in REQUIRED_SKILLS:
        sk = ROOT / 'skills' / s / 'SKILL.md'
        if not sk.exists(): print(f'warning: skills/{s}/SKILL.md not found (git-ignored, local only)')
    names = []
    for sk in sorted((ROOT / 'skills').glob('*/SKILL.md')):
        m = re.search(r'^name:\s*(\S+)', sk.read_text(encoding='utf-8'), re.M)
        names.append(m.group(1) if m else None)
        if m and m.group(1) != sk.parent.name:
            errs.append(f'skill name {m.group(1)!r} != folder {sk.parent.name!r}')
    if len(names) != len(set(names)): errs.append('duplicate skill names')

    if CHANGELOG.exists():
        m = re.search(r'^## \[(\d+\.\d+\.\d+)\]', CHANGELOG.read_text(encoding='utf-8'), re.M)
        if not m or m.group(1) != version:
            errs.append(f'CHANGELOG.md top entry is {m.group(1) if m else None}, VERSION is {version}')

    pages = site_pages()
    if not pages: errs.append('no site pages found')
    stale = build_pages.build(check=True)
    if stale: errs.append('pages differ from src/page.html + src/pages.json: ' + ', '.join(stale) + ' (run: python scripts/build_pages.py)')
    for p in versioned_pages():
        t = p.read_text(encoding='utf-8'); n = p.name
        for label, pat in [('html data-version', r'<html[^>]*\bdata-version="([^"]*)"'),
                           ('meta cdra-version', r'<meta name="cdra-version" content="([^"]*)"'),
                           ('visible version', r'<span data-cdra-version>v([^<]*)</span>')]:
            m = re.search(pat, t)
            if not m: errs.append(f'{n}: {label} missing')
            elif m.group(1) != version: errs.append(f'{n}: {label} is {m.group(1)}, VERSION is {version}')
        vp = re.findall(r'<meta[^>]*name="viewport"[^>]*>', t)
        if len(vp) != 1: errs.append(f'{n}: need exactly one viewport meta, found {len(vp)}')
        elif not re.search(r'user-scalable\s*=\s*(no|0)', vp[0]): errs.append(f'{n}: viewport must block zoom (owner decision v1.13.12)')
        for img in re.findall(r'<img\b[^>]*>', t):
            if not re.search(r'\balt=', img): errs.append(f'{n}: <img> without alt: {img[:60]}')
        for key in (('og:image', 'twitter:image') if p in pages else ()):
            m = re.search(r'<meta (?:property|name)="%s" content="([^"]+)"' % key, t)
            if not m: errs.append(f'{n}: {key} missing')
            elif m.group(1).startswith(BASE_URL):
                f = ROOT / urllib.parse.unquote(m.group(1)[len(BASE_URL):])
                if not f.exists(): errs.append(f'{n}: {key} file not found: {f.relative_to(ROOT)}')
        for rel in re.findall(r'<source[^>]*\bsrcset="([^"]+)"', t):
            if not (ROOT / urllib.parse.unquote(rel.lstrip('/'))).exists(): errs.append(f'{n}: <source srcset> file not found: {rel}')
        if p in pages:   # trust signals: valid JSON-LD that points to the official site, plus a visible link to it
            lds = re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S)
            if len(lds) != 1: errs.append(f'{n}: need exactly one JSON-LD block, found {len(lds)}')
            else:
                try:
                    g = json.loads(lds[0]).get('@graph', [])
                    aid = 'https://settwor.com.pl/#artist'
                    if any(x.get('@id') == aid for x in g): errs.append(f'{n}: JSON-LD must not define the entity {aid} (reference it by @id only, docs/SEO.md)')
                    if not any((x.get('creator') or {}).get('@id') == aid for x in g): errs.append(f'{n}: JSON-LD creator must be {{"@id": "{aid}"}}')
                except ValueError as e: errs.append(f'{n}: JSON-LD is not valid JSON ({e})')
            if 'href="https://settwor.com.pl/"' not in t: errs.append(f'{n}: no visible link to https://settwor.com.pl/')
        # rule 8 (owner exception, v1.11.16): JSON-LD plus exactly one local file, js/tilt.js, and (v1.14.0: tilt + pull-to-refresh) on every site page
        for tag in re.findall(r'<script\b[^>]*>', t):
            if 'application/ld+json' in tag or tag == TILT_TAG or tag == SHARE_TAG: continue
            errs.append(f'{n}: <script> not allowed (only JSON-LD, {TILT_TAG} and, on award pages, {SHARE_TAG}; see AGENTS.md rule 8): {tag[:80]}')
        if (p in pages) and TILT_TAG not in t: errs.append(f'{n}: script js/tilt.js missing')
        if 'class="plaque"' in t and SHARE_TAG not in t: errs.append(f'{n}: script js/share.js missing (award page)')
        if 'class="plaque"' not in t and SHARE_TAG in t: errs.append(f'{n}: js/share.js only belongs on award pages')

    # v1.15.0: the embeddable widget pages (embed/*.html) must stay script-free, noindex and carry the version; they are generated, build_pages --check already compares the text
    for q in sorted((ROOT / 'embed').glob('*.html')) if (ROOT / 'embed').is_dir() else []:
        t = q.read_text(encoding='utf-8'); n = 'embed/' + q.name
        if re.search(r'<script\b', t, re.I): errs.append(f'{n}: widget pages must have no <script> (AGENTS.md rule 8)')
        if 'name="robots" content="noindex, nofollow"' not in t: errs.append(f'{n}: widget page must be noindex, nofollow')
        m = re.search(r'<meta name="cdra-version" content="([^"]*)"', t)
        if not m or m.group(1) != version: errs.append(f'{n}: meta cdra-version is {m.group(1) if m else None}, VERSION is {version}')
        if 'href="../css/embed.css"' not in t: errs.append(f'{n}: ../css/embed.css is not linked')
        for tag in re.findall(r'<(?:img|link)\b[^>]*>', t):
            if 'rel="canonical"' not in tag and re.search(r'(?:src|href)="(?:https?:)?//(?!settwor\.com\.pl/|settwor\.github\.io/)', tag): errs.append(f'{n}: external resource not allowed in a widget: {tag[:80]}')

    # v1.16.48: no local .html link in any page, permanent redirects up to date
    for q in sorted(ROOT.glob('*.html')) + sorted((ROOT / 'embed').glob('*.html')):
        t = q.read_text(encoding='utf-8')
        if build_pages.clean_links(t) != t: errs.append(f'{q.relative_to(ROOT).as_posix()}: local link with .html (use the address without it)')
    if not REDIRECTS.exists() or REDIRECTS.read_text(encoding='utf-8') != redirects_text():
        errs.append('_redirects is missing or out of date (run: python scripts/release.py sync)')

    sm = SITEMAP.read_text(encoding='utf-8') if SITEMAP.exists() else ''
    for p in pages:
        loc = BASE_URL if p.name == 'index.html' else BASE_URL + build_pages.public_url(p.name)
        if f'<loc>{loc}</loc>' not in sm: errs.append(f'sitemap.xml: missing {loc} (run: python scripts/release.py sitemap)')
    if not (ROOT / 'robots.txt').exists(): errs.append('robots.txt missing')

    css = (ROOT / 'css' / 'style.css').read_text(encoding='utf-8')
    if re.search(r'(min|max)-device-(width|height)', css): errs.append('css/style.css: device-width/height media queries are forbidden')
    if re.search(r'@media[^{]*prefers-reduced-motion', css) is None: errs.append('css/style.css: prefers-reduced-motion block missing')

    # the one allowed script stays small and harmless (owner exception to rule 8): local, no network, no storage, no libraries
    js = (ROOT / TILT_FILE).read_text(encoding='utf-8') if (ROOT / TILT_FILE).exists() else ''
    if len(js.encode('utf-8')) > 8192: errs.append(f'{TILT_FILE}: over 8 KB — the exception is for a small file')
    for bad in (r'\bfetch\s*\(', r'XMLHttpRequest', r'\bimport\s*\(', r'\bWebSocket\b', r'sendBeacon', r'sessionStorage', r'document\.cookie', r'\beval\s*\(', r'new\s+Function', r'https?://'):
        # (the header comment may mention words; only code lines are checked)
        code = re.sub(r'/\*.*?\*/', '', js, flags=re.S)
        # v1.14.14 (owner): the ONE allowed storage use is localStorage key 'cdra-theme' (the remembered footer theme choice); nothing else
        if re.search(bad, code): errs.append(f'{TILT_FILE}: forbidden pattern {bad}')

    # v1.14.15 (owner): the second allowed script, the share window: local, small, no network, no storage
    sjs = (ROOT / SHARE_FILE).read_text(encoding='utf-8') if (ROOT / SHARE_FILE).exists() else ''
    if len(sjs.encode('utf-8')) > 4096: errs.append(f'{SHARE_FILE}: over 4 KB')
    scode = re.sub(r'/\*.*?\*/', '', sjs, flags=re.S)
    for bad in (r'\bfetch\s*\(', r'XMLHttpRequest', r'\bimport\s*\(', r'\bWebSocket\b', r'sendBeacon', r'localStorage', r'sessionStorage', r'indexedDB', r'document\.cookie', r'\beval\s*\(', r'new\s+Function', r'https?://'):
        if re.search(bad, scode): errs.append(f'{SHARE_FILE}: forbidden pattern {bad}')

    code_js = re.sub(r'/\*.*?\*/', '', js, flags=re.S)
    if re.search(r'localStorage', code_js) and (len(re.findall(r'localStorage', code_js)) > 3 or "K = 'cdra-theme'" not in code_js):
        errs.append(f'{TILT_FILE}: localStorage may only be used for the key cdra-theme (theme choice)')
    if re.search(r'sessionStorage|indexedDB|document\.cookie', code_js): errs.append(f'{TILT_FILE}: no other storage allowed')

    # rule 9 (v1.14.3): the Q&A screens are never in the fit debt, every question is built the same way (panel parts for the compact steps)
    debt_file = ROOT / 'scripts' / 'fit_debt.json'
    if not debt_file.exists(): errs.append('scripts/fit_debt.json missing (rule 9: write it with python scripts/audit_layout.py --write-debt)')
    else:
        try:
            debt = json.loads(debt_file.read_text(encoding='utf-8'))
            for k in debt:
                if k.split('|')[0] in ('index.html', 'AWARD-STANDARDS.html') and k.split('|')[1] == 's3': errs.append(f'fit_debt.json: the Q&A screen must always fit, not in debt: {k}')
        except ValueError as e: errs.append(f'scripts/fit_debt.json is not valid JSON ({e})')
    for p in pages:
        t = p.read_text(encoding='utf-8')
        if 'class="faq"' in t:
            nd = len(re.findall(r'<details name="faq">', t))
            if nd != len(re.findall(r'<details', t)): errs.append(f'{p.name}: every FAQ <details> needs name="faq" (one answer open at a time)')
            if nd != t.count('class="faq-a"') or nd != t.count('class="faq-q"'): errs.append(f'{p.name}: every FAQ question needs a .faq-a answer box with a .faq-q heading (rule 9, AGENTS.md 13(y))')
            if t.count('class="faq-hint"') != 1: errs.append(f'{p.name}: the FAQ needs exactly one .faq-hint')

    if errs:
        print('CHECK FAILED:'); [print('  -', e) for e in errs]; sys.exit(1)
    print(f'check: OK (version {version}, {len(pages)} pages, {len(names)} skills)')


def bump(level, note):
    a, b, c = map(int, read_version().split('.'))
    a, b, c = {'major': (a + 1, 0, 0), 'minor': (a, b + 1, 0), 'patch': (a, b, c + 1)}[level]
    new = f'{a}.{b}.{c}'
    VERSION_FILE.write_text(new + '\n', encoding='utf-8', newline='\n')
    today = datetime.date.today().isoformat()
    entry = f'## [{new}] - {today}\n\n- {note or "TODO: describe the change"}\n\n'
    t = CHANGELOG.read_text(encoding='utf-8') if CHANGELOG.exists() else '# Changelog\n'
    i = t.find('\n## [')
    t = (t[:i + 1] + entry + t[i + 1:]) if i != -1 else t.rstrip() + '\n\n' + entry
    CHANGELOG.write_text(t, encoding='utf-8', newline='\n')
    build_sitemap(today)
    print(f'bump: {level} -> {new}')
    sync(new)
    return new


def excluded(rel):
    parts = rel.parts
    return any(fnmatch.fnmatch(x, pat) for x in parts for pat in EXCLUDE)


def build_zip(version):
    DIST.mkdir(exist_ok=True)
    out = DIST / archive_name(version)
    if out.exists(): out.unlink()
    files = [p for p in sorted(ROOT.rglob('*')) if p.is_file() and not excluded(p.relative_to(ROOT))]
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            z.write(p, p.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(out) as z:
        assert z.read('VERSION').decode().strip() == version, 'VERSION inside archive does not match'
        assert z.testzip() is None
    print(f'zip: {out.relative_to(ROOT)}  ({len(files)} files, {out.stat().st_size/1024/1024:.1f} MB)')
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['check', 'sync', 'sitemap', 'bump', 'zip', 'release'])
    ap.add_argument('level', nargs='?', choices=['patch', 'minor', 'major'])
    ap.add_argument('--note', default='')
    a = ap.parse_args()
    if a.cmd in ('bump', 'release') and not a.level: ap.error(f'{a.cmd} needs patch|minor|major')
    if a.cmd == 'check': check(read_version())
    elif a.cmd == 'sync': sync(read_version())
    elif a.cmd == 'sitemap': build_sitemap()
    elif a.cmd == 'bump': bump(a.level, a.note)
    elif a.cmd == 'zip': v = read_version(); sync(v); build_sitemap('keep'); check(v); build_zip(v)
    elif a.cmd == 'release': v = bump(a.level, a.note); check(v); build_zip(v)


if __name__ == '__main__':
    main()
