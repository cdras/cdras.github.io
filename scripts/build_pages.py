#!/usr/bin/env python3
"""
CDRA — генератор страниц наград из одного шаблона.

    python scripts/build_pages.py            # пересобрать index.html + 4 страницы наград в корне
    python scripts/build_pages.py --check    # ничего не писать; код 1, если файлы в корне отличаются от шаблона

Общая разметка:  src/page.html     (плейсхолдеры {{ИМЯ}} и блоки {{#ИМЯ}} на отдельной строке)
Данные наград:   src/pages.json    (потоки, даты, обложки, тексты)
Также (v1.13.15): между маркерами theme-css в css/style.css лежат ДВЕ копии тёмной темы, их делает этот скрипт из src/dark.css.
Версия берётся из файла VERSION. Руками править сгенерированные HTML нельзя — правка пропадёт
при следующей сборке; меняй шаблон/данные и запускай этот скрипт (release.py делает это сам).
"""
import datetime, json, pathlib, re, sys, urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / 'src' / 'page.html'
DATA = ROOT / 'src' / 'pages.json'
HOME = ROOT / 'src' / 'home.html'   # body of the home page; its <head> comes from src/page.html
STORY_DIR = 'images/story'   # v1.16.0: story pictures (make_story.py); an absorbed award loses its picture
REGISTRY = ROOT / 'src' / 'registry.html'   # body of the award-registry page (v1.14.21)
STANDARDS = ROOT / 'src' / 'standards.html'   # body of the award-standards page (v1.11.0)
DARK_SRC = ROOT / 'src' / 'dark.css'   # v1.13.15: the one source of the dark-theme rules; copied into css/style.css by dark_region()
STYLE = ROOT / 'css' / 'style.css'
EMBED_TPL = ROOT / 'src' / 'embed.html'              # v1.15.0: the embeddable plaque widget (iframe page), one per award and theme
EMBED_GUIDE_TPL = ROOT / 'src' / 'embed-guide.html'  # v1.15.0: EMBED.html, the "how to add an award to your site" page
EMBED_SIZES = ROOT / 'src' / 'embed-sizes.json'      # measured widget height per award at the 504 px width (scripts/measure_embed.py)
EMBED_DIR = 'embed'
EMBED_THEMES = ('light', 'dark')
EMBED_W, EMBED_H_DEFAULT = 504, 626                   # 31.5rem at 16px; the height is measured per award, this is the fallback


# v1.16.13 (owner: the «own award, not an official certification» statement must be on the FIRST screen, not only in the
# collapsed Q&A, so nobody (an AI included) can write «got gold» without «from himself»). ONE source for the visible line
# (every page's #s1) and for the plain-text tail of the meta descriptions of the award pages and the home page.
OWN_NOTE = '<strong>Self-awarded by SETTWOR.</strong> Not an official certification.'
OWN_NOTE_DESC = ' Self-awarded by SETTWOR, not an official certification.'


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


def url_quote(path):
    return urllib.parse.quote(path, safe='/')


def public_url(path):
    """v1.16.47: the public address of a page = file name WITHOUT .html. Cloudflare (wrangler assets, html_handling auto)
    redirects /X.html -> /X, so canonical, og:url, JSON-LD and the sitemap must name /X, or Google sees a canonical that redirects."""
    return url_quote(path[:-5] if path.endswith('.html') else path)


# v1.16.48: local links without .html. The host redirects every /X.html to /X, so no page may link to the .html address.
_LOCAL_HREF = re.compile(r'(<(?:a|link)\b[^>]*?\bhref=")(?!https?:|//|mailto:)([^"#?]*?)\.html((?:[#?][^"]*)?")')


def clean_links(text):
    def sub(m):
        path = m.group(2)
        if path == 'index': path = './'
        elif path.endswith('/index'): path = path[:-5]
        return m.group(1) + path + m.group(3)
    return _LOCAL_HREF.sub(sub, text)


def hero_src(h):
    return h.get('src') or (h.get('sleeve') and f'{h["sleeve"]}.{h["ext"]}') or f'{h["base"]}.{h["ext"]}'


def zoom_parts(h):
    """v1.11.9 (task 13.2): tap the cover to enlarge it. Pure CSS: a checkbox before <main>, the cover inside a <label>, a full-screen
    <label> as the way out. Returns (toggle, box) markup for the two placeholders; both are empty without a hero."""
    if not h:
        return '', ''
    toggle = '  <input type="checkbox" id="zoom" class="zoom-toggle" aria-label="Enlarge the cover">'
    box = ('  <label class="zoom-box" for="zoom">\n'
           f'    <span class="zoom-tilt"><img src="{hero_src(h)}" class="zoom-img" alt="{esc(h["alt"])}" width="{h["w"] if not h.get("sleeve") else 668}" height="{h["h"] if not h.get("sleeve") else 668}" decoding="async"></span>\n'
           '    <span class="zoom-close">Close</span>\n'
           '  </label>')
    return toggle, box


def hero_picture(h):
    return '<label class="zoom-cover" for="zoom">' + _hero_picture(h) + '</label>'


def _hero_picture(h):
    if h.get('sleeve'):
        # v1.9.9 (task 12.4, part 1): plain cover + a disc drawn in CSS (metal from body[data-tier]).
        # The box keeps the old 900:668 proportions, so the screen heights do not change.
        return (f'<span class="cover {h["cls"]} has-disc"><span class="disc" aria-hidden="true"></span>'
                f'<img src="{h.get("src") or h["sleeve"] + "." + h["ext"]}" class="sleeve" alt="{esc(h["alt"])}" '
                f'width="668" height="668" fetchpriority="high" decoding="sync"></span>')
    return (f'<img src="{h.get("src") or h["base"] + "." + h["ext"]}" class="cover {h["cls"]}" alt="{esc(h["alt"])}" '
            f'width="{h["w"]}" height="{h["h"]}" fetchpriority="high" decoding="sync">')


def fact_link(label, url, aria=None):
    """One link of a fact row. v1.11.10: optional aria-label (it always contains the visible label); a mailto: link opens no new tab."""
    attrs = ' rel="noopener"' + ('' if url.startswith('mailto:') else ' target="_blank"')
    if aria:
        attrs += f' aria-label="{esc(aria)}"'
    return f'<a class="fact-link" href="{esc(url)}"{attrs}>{esc(label)}</a>'


def share_links(url, title, text):
    """v1.11.10 (task 13.3): plain share links built from the page URL: no scripts, no trackers, no extra parameters.
    Telegram and X open their own share pages in a new tab; e-mail opens the visitor's mail app."""
    q = lambda v: urllib.parse.quote(v, safe='')
    return [('Telegram', f'https://t.me/share/url?url={q(url)}&text={q(text)}', 'Share on Telegram'),
            ('X', f'https://twitter.com/intent/tweet?text={q(text)}&url={q(url)}', 'Share on X'),
            ('Email', f'mailto:?subject={q(title)}&body={q(text + chr(10) + url)}', 'Share by email')]


def facts_block(facts):
    out = []
    for dt, dd, light, *href in facts:
        cls = ' class="is-light is-links"' if (light and href) else (' class="is-light"' if light else '')
        if dt == 'Share':   # v1.11.10: no dot separators, the links sit in a wrapping row (see css «v1.11.10»)
            cls = ' class="is-light is-links is-share"'
        if not href:
            text = esc(dd)
        else:   # href[0] = list of (label, url): several links in one row (v1.10.5)
            text = ' <span aria-hidden="true">·</span> '.join(fact_link(*x) for x in href[0])
        if dt == 'Award code' and not href:   # v1.14.21: the code opens its line in the award registry
            text = f'<a class="fact-link" href="AWARD-REGISTRY.html#{esc(dd)}">{esc(dd)}</a>'
        out += ['            <div class="fact-code">' if dt == 'Award code' else '            <div>', f'              <dt>{esc(dt)}</dt>',
                f'              <dd{cls}>{text}</dd>', '            </div>']
    return out


def card_art(hero):
    """Cover of a home card; for the track awards a small CSS disc peeks out from under it (v1.9.10, task 12.4 part 2)."""
    s = min(hero["w"], hero["h"])
    img = (f'<img src="{hero.get("src") or hero["base"] + "." + hero["ext"]}" class="card-cover" alt="" width="{s}" height="{s}" '
           f'loading="lazy" decoding="async">')
    if hero.get('disc'):
        return ['                <span class="card-art has-disc"><span class="disc" aria-hidden="true"></span>' + img + '</span>']
    return ['                ' + img]


def earned_awards(d):
    """v1.11.2 (owner): the track awards come from the standards table. A recorded milestone (src/pages.json › milestones:
    streams + date) becomes an award page only when its number equals the Single number of a level in `standards`; the level
    name and the metal come from that level. Change a number in `standards` and the page appears or disappears by itself."""
    out = []
    for m in d['milestones']:
        n = int(m['streams'].replace(',', ''))
        for lv in d['standards']['levels']:
            if lv['values'][0] == n:
                out.append({**m, 'tier': lv['tier'], 'level': lv['name'], 'n': n})
                break
    return sorted(out, key=lambda a: a['n'])


def earned_album(d):
    """v1.12.0: the album award follows the Album column of `standards` the same way the track awards follow the Single column.
    Returns None when the number is not a level of the Album column (no page then)."""
    a = d.get('album_award')
    if not a:
        return None
    n = int(a['streams'].replace(',', ''))
    for lv in d['standards']['levels']:
        if lv['values'][1] == n:
            return {**a, 'tier': lv['tier'], 'level': lv['name']}
    return None


def earned_artist(d):
    """v1.13.0 (owner: the artist award may show its level and a disc now): level and metal come from the Artist column of `standards`.
    No match = no level (the page still exists, as before)."""
    a = dict(d['artist_page'])
    n = int(a['streams'].replace(',', ''))
    a['tier'] = None
    for lv in d['standards']['levels']:
        if lv['values'][2] == n:
            a['tier'], a['level'] = lv['tier'], lv['name']
            break
    return a


def parse_date(s):
    """v1.12.0: award dates may be exact («May 1, 2025»), a month («October 2026») or a season («Winter 2026»), as the owner gives them."""
    s = s.strip()
    for f in ('%B %d, %Y', '%B %Y'):
        try:
            return datetime.datetime.strptime(s, f).date()
        except ValueError:
            pass
    season, year = s.split()
    return datetime.date(int(year), {'Winter': 1, 'Spring': 4, 'Summer': 7, 'Autumn': 10, 'Fall': 10}[season], 1)


def date_on(s):
    """'on May 1, 2025' for an exact date, 'in October 2026' for a month or a season."""
    return ('on ' if ',' in s else 'in ') + s


# v1.14.17 (owner: every award gets a code, strict-looking, with a meaning).
# <KIND>-<LEVEL>-<YY>-<NNNN>-<C>   e.g. SGL-GLD-26-0003-X   (v1.14.22, owner: no «CDRA» at the start; the check character was recalculated without it)
#   KIND  SGL single / ALB album / ART artist  (the column of the standards table the award was earned in)
#   LEVEL BRZ SLV GLD PLT MPT DIA             (the level; with KIND it fixes the stream number in the standards)
#   YY    year of the award date
#   NNNN  permanent serial number of the award (src/pages.json "no"; never reused, never renumbered)
#   C     check character: sum of (position * ASCII code) over the characters before it without the dashes, positions from 1, modulo 32, written in the alphabet 0-9 A-Z without I L O U; a typo in a code is detectable
CODE_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
CODE_LEVEL = {'Bronze': 'BRZ', 'Silver': 'SLV', 'Gold': 'GLD', 'Platinum': 'PLT', 'Multi-platinum': 'MPT', 'Diamond': 'DIA'}


def award_code(kind, level, date, no):
    body = f"{kind}-{CODE_LEVEL[level]}-{parse_date(date).year % 100:02d}-{int(no):04d}"
    raw = body.replace('-', '')
    check = CODE_ALPHABET[sum((i + 1) * ord(c) for i, c in enumerate(raw)) % 32]
    return f"{body}-{check}"


def with_code(a, kind):
    if a and a.get('level') and a.get('no'):
        a['code'] = award_code(kind, a['level'], a['date'], a['no'])
    return a


def load_data():
    d = json.loads(DATA.read_text(encoding='utf-8'))
    earned = earned_awards(d)
    # v1.16.0 (owner: "a new, stronger award fully replaces and covers the old one"): ABSORPTION. Of all the track awards a track has earned,
    # only the strongest one is alive: it takes the old ones over. The weaker ones get no card, no place in the lists, no code row and no
    # preview picture; their old page and widget addresses are not broken, they show the strongest award instead (see redirects()).
    d['awards'] = [with_code(a, 'SGL') for a in earned[-1:]]
    d['absorbed'] = earned[:-1]
    d['album'] = with_code(earned_album(d), 'ALB')
    d['artist_page'] = with_code(earned_artist(d), 'ART')
    d['redirects'] = redirects(d)
    return d


def redirects(d):
    """v1.16.0: every old award address that must lead to the award that replaced it: {file, to, what, streams, widget}.
    (1) track awards absorbed by the strongest one (computed: all earned milestones except the top one; their widget pages existed, so they are kept as
    copies of the new widget); (2) `superseded` in src/pages.json: older album/artist (or track) awards the owner replaced by hand
    (`category` = track | album | artist; `widget: true` only if that award had a widget page)."""
    tr = d['track']
    top = {'track': d['awards'][-1] if d['awards'] else None, 'album': d.get('album'), 'artist': d['artist_page']}
    what = {'track': tr['name'], 'album': tr['album'], 'artist': tr['artist']}
    alive = {a['file'] for a in d['awards']} | ({d['album']['file']} if d.get('album') else set()) | {d['artist_page']['file']}
    out = []
    for a in d['absorbed']:
        if top['track']:
            out.append({'file': a['file'], 'to': top['track']['file'], 'what': what['track'], 'streams': top['track']['streams'], 'widget': True})
    for s in d.get('superseded', []):
        t = top.get(s['category'])
        if t:
            out.append({'file': s['file'], 'to': t['file'], 'what': what[s['category']], 'streams': t['streams'], 'widget': bool(s.get('widget'))})
    return [r for r in out if r['file'] not in alive]


def redirect_stub(d, r):
    """Tiny static redirect page (meta refresh + canonical, no noindex: noindex with a canonical sends Google conflicting signals; not in the sitemap: it has no screens, rule 6a keeps the address alive)."""
    to = public_url(r['to'])
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>Moved | CDRA</title>\n'
            f'<meta http-equiv="refresh" content="0; url={to}">\n<link rel="canonical" href="{d["base_url"] + public_url(r["to"])}">\n</head>\n'
            f'<body>\n<p>This page moved to <a href="{to}">{esc(r["what"])}, {r["streams"]} streams award</a>.</p>\n</body>\n</html>\n')


def join_and(items):
    return items[0] if len(items) == 1 else ', '.join(items[:-1]) + ' and ' + items[-1]


def home_texts(d):
    """Home texts that list the awards: generated, so they follow the standards table."""
    nums = [a['streams'] for a in d['awards']]; tr = d['track']; art = d['artist_page']; alb = d.get('album')
    words = {1: 'One', 2: 'Two', 3: 'Three', 4: 'Four', 5: 'Five', 6: 'Six', 7: 'Seven', 8: 'Eight'}
    total = len(nums) + (1 if alb else 0) + 1
    bits = ([f"{join_and(nums)} for the track"] if nums else []) + ([f"{alb['streams']} for the album"] if alb else []) + [f"{art['streams']} for the artist"]
    lead = f"{words.get(total, total)} {'awards' if total > 1 else 'award'} for all-time streams: " + join_and(bits) + "."
    which = (f"The {join_and(nums)} {'awards are' if len(nums) > 1 else 'award is'} for the track “{esc(tr['name'])}” from the album {esc(tr['album'])}, "
             f"released on {esc(tr['release'])}. " if nums else '') \
          + (f"The {alb['streams']} award is for the album {esc(tr['album'])}. " if alb else '') \
          + f"The {art['streams']} award is for {esc(tr['artist'])} as an artist."
    parts = [f"{a['streams']} for the track {date_on(a['date'])}" for a in d['awards']] \
          + ([f"{alb['streams']} for the album {date_on(alb['date'])}"] if alb else []) + [f"{art['streams']} for the artist {date_on(art['date'])}"]
    dates = '; '.join(parts) + '.'
    # v1.11.15: figures for the register strip on the first screen; all from pages.json, so they follow the awards list
    def short_n(n): return f'{n / 1_000_000:g}M' if n >= 1_000_000 else f'{n // 1000}K'
    allr = d['awards'] + ([alb] if alb else []) + [art]
    top = max(int(a['streams'].replace(',', '')) for a in allr)
    last = max(allr, key=lambda a: parse_date(a['date']))
    ld = parse_date(last['date'])
    return {'HOME_LEAD': lead, 'HOME_WHICH': which, 'HOME_DATES': dates,
            'HOME_COUNT': str(total), 'HOME_TOP': short_n(top), 'HOME_TOP_FULL': f'{top:,}',
            'HOME_LATEST': ld.strftime('%b %Y'), 'HOME_LATEST_FULL': last['date'],
            # v1.16.3 (owner: «more information on the first-screen plaque»): the newest award as a strip with its disc, level, name, streams and registry code
            'HOME_NEWEST_TIER': (f' data-tier="{last["tier"]}"' if last.get('tier') else ''),
            'HOME_NEWEST_WHAT': esc(' · '.join(x for x in [last.get('level', ''), last.get('kind', 'Single')] if x)),
            'HOME_NEWEST_NAME': esc({'Single': tr['name'], 'Album': tr['album']}.get(last.get('kind', 'Single'), tr['artist'])),
            'HOME_NEWEST_STREAMS': last['streams'],
            'HOME_NEWEST_CODE': esc(last.get('code', '')),
            'HOME_NEWEST_HREF': url_quote(last['file'])}


def level_shown(a, d):
    """Level name of an earned award (set by earned_awards), '' for the artist award."""
    return a.get('level', '')
    n = int(a['streams'].replace(',', ''))
    for lv in d['standards']['levels']:
        if lv['tier'] == tier:
            return tier.capitalize() if n >= lv['values'][0] else ''
    return ''


def cards_block(items, d):
    """Home page cards: one link per award, with the tier named in text (not by colour alone)."""
    out = []
    for a, hero, name in items:
        out += [
            '            <li>',
            f'              <a class="award-card"{" data-tier=" + chr(34) + a["tier"] + chr(34) if a.get("tier") else ""} href="{url_quote(a["file"])}">',
            *card_art(hero),
            '                <span class="card-text">',
            f'                  <span class="card-name">{esc(name)}</span>',
            f'                  <span class="card-kind">{esc(a.get("kind", "Single"))}</span>',
            f'                  <span class="card-num">{a["streams"]}</span>',
            f'                  <span class="card-sub">all-time streams{" · " + level_shown(a, d) if level_shown(a, d) else ""}</span>',
            f'                  <span class="card-date"><span>{esc(a["date"])}</span>{" <span class=" + chr(34) + "card-days" + chr(34) + ">· " + milestone_days(d["track"], a) + "</span>" if "n" in a else ""}</span>',
            *([f'                  <span class="card-code">{esc(a["code"])}</span>'] if a.get('code') else []),
            '                </span>',
            '                <img src="images/link.svg" class="icon" alt="" width="38" height="38" loading="lazy" decoding="async">',
            f'                <span class="visually-hidden"> — open the award page for {esc(name)}, {a["streams"]} streams</span>',
            '              </a>',
            '            </li>']
    return out


def registry_items(d):
    """v1.14.21 (owner: the award code gets a page): every award on the site, in the order of the home page (tracks, album, artist)."""
    tr = d['track']
    items = [(a, 'Single', tr['name']) for a in d['awards']]
    if d.get('album'): items.append((d['album'], 'Album', tr['album']))
    items.append((d['artist_page'], 'Artist', tr['artist']))
    return [(a, kind, name) for a, kind, name in items if a.get('code')]


def reg_list(d):
    """List of the page «Award registry»: code, what it was earned for, level, date; each row opens the award page. The id of a row is the code itself, so a link can end in #CODE."""
    out = ['          <ol class="rr-list">']
    for a, kind, name in registry_items(d):
        tier = f' data-tier="{a["tier"]}"' if a.get('tier') else ''
        disc = f'<span class="mini-disc" aria-hidden="true"{tier}></span>' if a.get('tier') else ''
        out += [f'            <li id="{esc(a["code"])}">',
                f'              <a class="rr-row" href="{url_quote(a["file"])}">',
                f'                <span class="rr-code">{esc(a["code"])}</span>',
                f'                <span class="rr-what">{disc}<span>{esc(a["level"])} · {kind} · {esc(name)}</span></span>',
                f'                <span class="rr-date">{esc(a["date"])} · {a["streams"]} streams</span>',
                '              </a>', '            </li>']
    return out + ['          </ol>']


def reg_parts(d):
    """«How to read a code»: the parts of the first code on the list, one row each (the meaning is fixed by the rule in award_code())."""
    a, kind, _ = registry_items(d)[0]
    k, lv, yy, no, c = a['code'].split('-')
    kinds = {'SGL': 'Single', 'ALB': 'Album', 'ART': 'Artist'}
    rows = [(k, f'Earned for: {kinds[k]} (SGL single, ALB album, ART artist)'), (lv, f'Level: {a["level"]}'),
            (yy, 'Year of the award date'), (no, 'Serial number, never used twice'), (c, 'Check character: it catches a typing mistake')]
    return [f'          <p class="rr-example">{esc(a["code"])}</p>', '          <dl class="rr-parts">'] + [f'            <div><dt>{esc(x)}</dt><dd>{esc(m)}</dd></div>' for x, m in rows] + ['          </dl>']


def short_num(n):
    """250000 -> 250K, 2500000 -> 2.5M (the narrow-screen form of a table number; the full number stays for screen readers)."""
    if n >= 1_000_000:
        v = n / 1_000_000
        return (f'{v:g}') + 'M'
    return f'{n // 1000}K'


def std_rows(std):
    """Rows of the award-standards table. A value of None means «not set yet» (shown as a dash, read as «not set»)."""
    out = []
    for lv in std['levels']:
        out += [f'            <tr data-tier="{lv["tier"]}">',
                f'              <th scope="row"><span class="lvl"><span class="mini-disc" aria-hidden="true"></span><span>{esc(lv["name"])}</span></span></th>']
        for v in lv['values']:
            if v is None:
                out.append('              <td><span aria-hidden="true">—</span><span class="visually-hidden">not set</span></td>')
            else:
                plus = '+' if lv.get('plus') else ''
                out.append(f'              <td><span class="n-full">{v:,}{plus}</span><span class="n-short" aria-hidden="true">{short_num(v)}{plus}</span></td>')
        out.append('            </tr>')
    return out


def disc_row(std):
    """Decorative row of the five metals on the first screen of the standards page (one disc per distinct tier)."""
    seen = []
    for lv in std['levels']:
        if lv['tier'] not in seen: seen.append(lv['tier'])
    return [f'          <div class="disc-row" aria-hidden="true">'] + [f'            <span class="mini-disc" data-tier="{t}"></span>' for t in seen] + ['          </div>']


def award_groups(d, url):
    """v1.14.17 (owner: «Other awards» must hold ALL the awards, not only one release): the register of every award on the site, grouped by what it was earned for
    (the track, the album, the artist). Same data as the home cards; the award of the open page is marked (aria-current)."""
    tr = d['track']
    groups = [(tr['name'], 'Single', d['awards']),
              (tr['album'], 'Album', [d['album']] if d.get('album') else []),
              (tr['artist'], 'Artist', [d['artist_page']])]
    # v1.14.33/36 (owner: small pictures of the releases in «Other awards», v1.14.36: next to EACH disc, not in the group title): the track and the album show the album cover (as the home cards do),
    # the artist shows the artist photo (the owner's own site, `src` of the settwor hero). Decorative (alt=""): the name stands next to it.
    album_cover = hero_src(d['heroes']['low'])
    art = {'Single': album_cover, 'Album': album_cover, 'Artist': hero_src(d['heroes']['settwor'])}
    # v1.16.9 (owner: «in Other awards remove the split by track; just plaques, and inside say whether it is a track, an album or an artist, and whose single or album it is, SETTWOR»):
    # one flat list; every award is its own plaque: number of streams, «Single · GOT ME UP 2 · SETTWOR» (the artist: «Artist · SETTWOR»), level and date.
    out = ['            <ul class="reg-list">']
    for name, kind, items in groups:
        for a in items:
            cur = ' aria-current="page"' if url.endswith(url_quote(a['file'])) else ''
            tier = f' data-tier="{a["tier"]}"' if a.get('tier') else ''
            level = esc(a['level']) if a.get('level') else ''
            meta = ' · '.join(x for x in (level, esc(a['date'])) if x)
            what = esc(f'{kind} · {name}' if kind != 'Artist' else f'Artist · {name}')
            if kind != 'Artist':
                what += ' · ' + esc(tr['artist'])
            whose = f' by {esc(tr["artist"])}' if kind != 'Artist' else ''
            out += [f'              <li{tier}>',
                    f'                <a class="reg-row" href="{url_quote(a["file"])}"{cur}>',
                    '                  <span class="mini-disc" aria-hidden="true"></span>',
                    f'                  <img src="{art[kind]}" class="reg-cover" alt="" width="668" height="668" loading="lazy" decoding="async">',
                    f'                  <span class="reg-main"><span class="reg-num">{a["streams"]}</span> <span class="reg-unit">streams</span></span>',
                    f'                  <span class="reg-what">{what}</span>',
                    f'                  <span class="reg-meta">{meta}</span>',
                    '                  <img src="images/link.svg" class="icon" alt="" width="38" height="38" loading="lazy" decoding="async">',
                    f'                  <span class="visually-hidden"> — {level + " " if level else ""}{kind.lower()} award for {esc(name)}{whose}, {a["streams"]} streams{", this page" if cur else ""}</span>',
                    '                </a>',
                    '              </li>']
    out += ['            </ul>']
    return out


def awards_block(awards, current):
    out = []
    for a in awards:
        cur = ' aria-current="page"' if a['file'] == current else ''
        out += [
            f'              <li data-tier="{a["tier"]}">',
            f'                <p class="award-date">{esc(a["date"])}</p>',
            f'                <a class="award-link" href="{a["file"]}"{cur}>',
            '                  <span class="mini-disc" aria-hidden="true"></span>',
            f'                  <span class="award-num">{a["streams"]}</span>',
            '                  <span class="award-unit">streams</span>',
            '                  <img src="images/link.svg" class="icon" alt="" width="38" height="38" loading="lazy" decoding="async">',
            f'                  <span class="visually-hidden"> — open award page for {a["streams"]} streams</span>',
            '                </a>',
            '              </li>']
    return out


def jsonld_graph(spec, d):
    """Structured data (JSON-LD) for one page. Every fact here must also be visible on the page."""
    base, tr, ar = d['base_url'], d['track'], d['artist']
    og = base + url_quote(spec['og'])
    # v1.16.16: the SETTWOR entity (type, sameAs, jobTitle) is defined ONCE, on https://settwor.com.pl/ (see docs/SEO.md).
    # CDRA only references it by @id and never redefines its type; ar['same_as'] in pages.json is the master copy for that site.
    page = {'@type': 'WebPage', '@id': spec['URL'] + '#webpage', 'url': spec['URL'], 'name': spec['TITLE'],
            'description': spec['DESC'], 'inLanguage': 'en',
            'isPartOf': {'@type': 'WebSite', '@id': base + '#website', 'name': 'CDRA', 'url': base},
            'primaryImageOfPage': {'@type': 'ImageObject', 'url': og},
            'creator': {'@id': ar['id']}}
    graph = []
    if spec.get('is_home'):
        graph.append({'@type': 'WebSite', '@id': base + '#website', 'name': 'CDRA',
                      'alternateName': d['home']['alt_names'], 'url': base, 'inLanguage': 'en',
                      'publisher': {'@id': ar['id']}, 'creator': {'@id': ar['id']}})
    if spec.get('about_track'):
        rec_id = base + '#' + tr['id']
        page['about'] = {'@id': rec_id}
        graph += [page, {'@type': 'MusicRecording', '@id': rec_id, 'name': tr['name'],
                         'byArtist': {'@id': ar['id']},
                         'inAlbum': {'@type': 'MusicAlbum', 'name': tr['album'], 'byArtist': {'@id': ar['id']}},
                         'datePublished': tr['release_iso'], 'genre': tr['genre'], 'sameAs': [tr['spotify'], tr['apple_music'], tr['youtube_music'], tr['youtube']]}]
    else:
        if not spec.get('no_about'):
            page['about'] = {'@id': ar['id']}
        graph.append(page)
    return {'@context': 'https://schema.org', '@graph': graph}


def milestone_days(tr, a):
    """v1.10.3: days from the track release (src/pages.json track.release_iso) to the award date: computed, not typed."""
    import datetime
    d0 = datetime.date.fromisoformat(tr['release_iso'])
    d1 = datetime.datetime.strptime(a['date'], '%B %d, %Y').date()
    return f"{(d1 - d0).days} days after release"


def page_specs(d):
    """Описание каждой страницы: поля шаблона. Здесь и только здесь различаются страницы."""
    base, tr = d['base_url'], d['track']
    specs = {}
    track_facts = [('Award for', tr['artist'], False), ('Date', None, True),
                   ('Label', tr['label'], True), ('Release Date', tr['release'], True)]
    for a in d['awards']:
        h = d['heroes'][a['hero']]
        title = f"{tr['name']} by {tr['artist']}: {a['streams']} streams award | CDRA"
        specs[a['file']] = dict(
            TITLE=title,
            DESC=f"CDRA award: {tr['name']} by {tr['artist']} reached {a['streams']} all-time streams." + OWN_NOTE_DESC,
            URL=base + public_url(a['file']), NUM=a['streams'], DATE=a['date'], CODE=a.get('code', ''), DED_TRACK=tr['name'], TIER=a['tier'], hero=h, current=a['file'],
            og=f"{d['og_dir']}/og-{a['file'][:-5]}.png",
            group1=[('p', 't-label', f"{a['level']} award for the track"), ('h1', 't-display', tr['name']), ('p', 't-title', tr['artist'])],
            facts=[(dt, a['date'] if dd is None else dd, lt) for dt, dd, lt in track_facts]
                  + [('Album', tr['album'], True), ('Genre', tr['genre'], True), ('Reached in', milestone_days(tr, a), True)]
                  + ([('Award code', a['code'], True)] if a.get('code') else [])
                  + [
                     ('Listen', '', True, [('Spotify', tr['spotify']), ('Apple Music', tr['apple_music']), ('YouTube Music', tr['youtube_music']), ('YouTube', tr['youtube'])])],
            award_label=None, about_track=True, is_home=False)
    alb = d.get('album')
    if alb:   # v1.12.0: album award page (Album column of the standards); only facts the owner gave: artist, date, label
        atitle = f"{tr['album']} by {tr['artist']}: {alb['streams']} streams award | CDRA"
        adesc = f"CDRA award: the album {tr['album']} by {tr['artist']} reached {alb['streams']} all-time streams." + OWN_NOTE_DESC
        specs[alb['file']] = dict(
            TITLE=atitle, DESC=adesc, URL=base + public_url(alb['file']), NUM=alb['streams'], DATE=alb['date'], CODE=alb.get('code', ''), DED_TRACK=tr['album'], TIER=alb['tier'],
            hero=d['heroes'][alb['hero']], current=None, og=f"{d['og_dir']}/og-{alb['file'][:-5]}.png",
            group1=[('p', 't-label', f"{alb['level']} award for the album"), ('h1', 't-display', tr['album']), ('p', 't-title', tr['artist'])],
            facts=[('Award for', tr['artist'], False), ('Date', alb['date'], True), ('Label', tr['label'], True)] + ([('Award code', alb['code'], True)] if alb.get('code') else [])
                  + ([('Listen', '', True, [('Spotify', d['album_spotify'])])] if d.get('album_spotify') else []),   # v1.14.18 (owner gave the album link)
            award_label='Awards for', about_track=False, is_home=False)
    s = d['artist_page']
    specs[s['file']] = dict(
        TITLE=f"{tr['artist']}: {s['streams']} streams award | CDRA",
        DESC=f"CDRA award: {tr['artist']} reached {s['streams']} all-time streams." + OWN_NOTE_DESC,
        URL=base + public_url(s['file']), NUM=s['streams'], DATE=s['date'], CODE=s.get('code', ''), DED_TRACK=None, TIER=s.get('tier') or '', hero=d['heroes'][s['hero']], current=None,
        og=f"{d['og_dir']}/og-{s['file'][:-5]}.png",
        group1=[('p', 't-label', f"{s['level']} award for the artist" if s.get('level') else 'Award for'), ('h1', 't-display', tr['artist'])],
        facts=[('Date', s['date'], True)] + ([('Award code', s['code'], True)] if s.get('code') else [])
              + [('Listen', '', True, [('Spotify', [u for u in d['artist']['same_as'] if 'open.spotify.com/artist' in u][0])]), ('Website', '', True, [('settwor.com.pl', d['artist']['url'])])],   # v1.14.18 (owner gave the artist links)
        award_label='Awards for', about_track=False, is_home=False)
    home = d['home']
    src = dict(specs[d['awards'][-1]['file'] if d['awards'] else d['artist_page']['file']])
    src.update(TITLE=home['title'], DESC=home['desc'].replace('{list}', join_and([a['streams'] for a in d['awards']] + ([alb['streams']] if alb else []) + [d['artist_page']['streams']])) + OWN_NOTE_DESC, URL=base, is_home=True, about_track=False, TIER='gold', body=HOME,
               og=f"{d['og_dir']}/og-{home['file'][:-5]}.png")   # v1.11.11: own preview card (was the last award's)
    specs[home['file']] = src
    # v1.11.0: the award-standards page: own body (src/standards.html), head from the shared template, no hero
    st = d['standards']
    specs[st['file']] = dict(
        TITLE=st['title'], DESC=st['desc'], URL=base + public_url(st['file']), NUM='', DATE='', CODE='', DED_TRACK=None, TIER='', hero=None, current=None,
        og=f"{d['og_dir']}/og-{st['file'][:-5]}.png", group1=[], facts=[], award_label=None,
        about_track=False, is_home=False, no_about=True, body=STANDARDS)
    # v1.14.21 (owner): the award registry page: every award with its code; own body (src/registry.html)
    rg = d['registry']
    specs[rg['file']] = dict(
        TITLE=rg['title'], DESC=rg['desc'], URL=base + public_url(rg['file']), NUM='', DATE='', CODE='', DED_TRACK=None, TIER='', hero=None, current=None,
        og=f"{d['og_dir']}/og-{rg['file'][:-5]}.png", group1=[], facts=[], award_label=None,
        about_track=False, is_home=False, no_about=True, body=REGISTRY)
    return specs


# ---------------------------------------------------------------------------------------------------------------------------
# v1.13.15: footer theme switch (Auto / Light / Dark), CSS only. The dark rules are written ONCE in src/dark.css and copied into
# css/style.css twice (between the theme-css markers): AUTO (system dark, unless the switch says Light) and FORCED (switch says Dark).
# :where() keeps the specificity of every copied rule equal to the original, so the cascade order stays exactly as in v1.13.9.
THEME_BEGIN = '/* >>> theme-css: generated from src/dark.css by scripts/build_pages.py (python scripts/build_pages.py). Do not edit between the markers. */'
THEME_END = '/* <<< theme-css */'
_LIGHT = 'input[name="theme"][value="light"]:checked'
_DARK = 'input[name="theme"][value="dark"]:checked'
SOLID_COND = '(prefers-reduced-transparency: reduce) or (prefers-contrast: more)'


def _split_commas(sel):
    out, depth, cur = [], 0, ''
    for ch in sel:
        if ch in '([': depth += 1
        elif ch in ')]': depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur.strip()); cur = ''
        else:
            cur += ch
    out.append(cur.strip())
    return [s for s in out if s]


def _prefix_rules(css, scope, root):
    """Prefix every style rule of `css` with the scope. `html`/`:root` rules (tokens, page background) become the scope's own element."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    out, i = [], 0
    while True:
        j = css.find('{', i)
        if j == -1:
            assert not css[i:].strip(), 'dark.css: text after the last rule'
            break
        prelude, depth, k = css[i:j].strip(), 1, j + 1
        while depth:
            c = css[k]
            depth += (c == '{') - (c == '}')
            k += 1
        body = css[j + 1:k - 1]
        if prelude.startswith('@'):   # @supports ... { rules }
            assert prelude.startswith('@supports'), f'dark.css: only @supports may wrap rules, found {prelude[:30]}'
            inner = _prefix_rules(body, scope, root)
            out.append(prelude + ' {\n' + '\n'.join('  ' + l if l else l for l in inner.split('\n')) + '\n}')
        else:
            sels = [root if s in (':root', 'html') else f'{scope} {s}' for s in _split_commas(prelude)]
            body = '\n'.join(l.rstrip() for l in body.rstrip().split('\n'))
            out.append(',\n'.join(sels) + ' {' + (body + ' }' if '\n' not in body else body + '\n}'))
        i = k
    return '\n'.join(out)


def dark_region():
    """The text between the theme-css markers of css/style.css, built from src/dark.css."""
    src = DARK_SRC.read_text(encoding='utf-8')
    base, _, solid = src.partition('\n/* @solid */\n')
    assert solid, 'src/dark.css: the "/* @solid */" line is missing'
    auto_scope, auto_root = f':where(html:not(:has({_LIGHT})))', f'html:not(:has({_LIGHT}))'
    forced_scope, forced_root = f':where(html:has({_DARK}))', f'html:has({_DARK})'
    blocks = [
        ('AUTO: the system is dark and the footer switch is not on Light', 'screen and (prefers-color-scheme: dark)', base, auto_scope, auto_root),
        ('FORCED: the footer switch is on Dark (any system setting)', 'screen', base, forced_scope, forced_root),
        ('AUTO, more contrast / less transparency', f'screen and (prefers-color-scheme: dark) and ({SOLID_COND})', solid, auto_scope, auto_root),
        ('FORCED, more contrast / less transparency', f'screen and ({SOLID_COND})', solid, forced_scope, forced_root),
    ]
    parts = [THEME_BEGIN]
    for title, cond, css, scope, root in blocks:
        body = _prefix_rules(css, scope, root)
        parts.append(f'/* {title} */\n@media {cond} {{\n' + '\n'.join('  ' + l if l else l for l in body.split('\n')) + '\n}')
    parts.append(THEME_END)
    return '\n'.join(parts) + '\n'


def sync_style(check=False):
    """Write (or, with check=True, only compare) the generated dark-theme region of css/style.css. Returns True when it was out of sync."""
    css = STYLE.read_text(encoding='utf-8')
    a, b = css.find(THEME_BEGIN), css.find(THEME_END)
    assert a != -1 and b != -1 and a < b, 'css/style.css: theme-css markers missing'
    new = css[:a] + dark_region() + css[b + len(THEME_END) + 1:]
    if new == css:
        return False
    if not check:
        STYLE.write_text(new, encoding='utf-8', newline='\n')
    return True


def theme_switch():
    """v1.13.15 (owner: «add a theme switch to the footer»): three radio buttons, no script. The page CSS reads the checked one with :has().
    The choice is remembered by js/tilt.js in localStorage key 'cdra-theme' (v1.14.14, owner); without the script it lives only in this page."""
    return [
        '          <div class="theme-switch" role="radiogroup" aria-label="Theme">',
        '            <label class="theme-opt"><input type="radio" name="theme" value="auto" checked><span>Auto</span></label>',
        '            <label class="theme-opt"><input type="radio" name="theme" value="light"><span>Light</span></label>',
        '            <label class="theme-opt"><input type="radio" name="theme" value="dark"><span>Dark</span></label>',
        '          </div>',
    ]


def render(template, spec, d, version):
    og = d['base_url'] + url_quote(spec['og'])
    blocks = {
        'JSONLD': ['  <script type="application/ld+json">' + json.dumps(jsonld_graph(spec, d), separators=(',', ':'), ensure_ascii=False) + '</script>'],
        # v1.11.16 (owner exception to rule 8): the one local script (js/tilt.js). v1.14.0: it also does pull-to-refresh, so it is on EVERY page (home, awards, standards)
        'TILT_JS': ['  <script src="js/tilt.js" defer></script>'],
        'HERO_GROUP1': [f'            <{t} class="{c}">{esc(x)}</{t}>' for t, c, x in spec['group1']],
        'FACTS': facts_block(spec['facts']),
        'AWARD_LABEL': [f'                <p class="t-label">{spec["award_label"]}</p>'] if spec['award_label'] else [],
        'AWARDS': awards_block(d['awards'], spec['current']),
        'AWARD_GROUPS': award_groups(d, spec['URL']),
        'HOME_TRACK_CARDS': cards_block([(a, {**d['heroes']['low'], 'base': 'images/GET_IT,Vol.1/GET_IT,Vol.1_cover', 'w': 668, 'h': 668, 'ext': 'webp', 'disc': True}, d['track']['name']) for a in d['awards']], d),
        'HOME_ALBUM_CARD': cards_block([(d['album'], {**d['heroes']['low'], 'base': 'images/GET_IT,Vol.1/GET_IT,Vol.1_cover', 'w': 668, 'h': 668, 'ext': 'webp', 'disc': True}, d['track']['album'])], d) if d.get('album') else [],
        'HOME_ARTIST_CARD': cards_block([(d['artist_page'], {**d['heroes']['settwor'], 'disc': True}, d['track']['artist'])], d),
        'STD_ROWS': std_rows(d['standards']),
        'STD_DISCS': disc_row(d['standards']),
        'REG_LIST': reg_list(d),
        'REG_PARTS': reg_parts(d),
        'THEME_SWITCH': theme_switch(),
    }
    S = lambda t: f'<span>{t}</span>'   # v1.13.1: every phrase is its own hop target
    ded = ' '.join([S('Presented to'), f"<strong>{esc(d['track']['artist'])}</strong>", S('to commemorate'), S(spec['NUM']), '<span class="nb">all-time</span>', S('streams')]
                   + ([S(f"of “{esc(spec['DED_TRACK'])}”")] if spec['DED_TRACK'] else []))
    inline = {**home_texts(d), 'OWN_NOTE': OWN_NOTE, 'DEDICATION': ded, 'DATE': esc(spec['DATE']), 'CODE': esc(spec.get('CODE', '')), 'VERSION': version, 'TITLE': esc(spec['TITLE']), 'DESC': esc(spec['DESC']), 'URL': spec['URL'],
              'OG_IMAGE': og, 'STORY': 'images/story/' + og.rsplit('/og-', 1)[-1], 'OG_ALT': esc(spec['DESC']), 'NUM': spec['NUM'], 'TIER': spec['TIER'], 'HERO_PICTURE': hero_picture(spec['hero']) if spec['hero'] else '',
              'ZOOM_TOGGLE': zoom_parts(spec['hero'])[0], 'ZOOM_BOX': zoom_parts(spec['hero'])[1]}
    if spec.get('body'):   # home and standards pages: <head> from the shared template, body from their own file
        template = template[:template.index('<body')] + spec['body'].read_text(encoding='utf-8')
    out = []
    for line in template.split('\n'):
        s = line.strip()
        if s.startswith('{{#') and s.endswith('}}'):
            out += blocks[s[3:-2]]
            continue
        for k, v in inline.items():
            line = line.replace('{{' + k + '}}', v)
        out.append(line)
    text = '\n'.join(out).replace('<body data-tier="">', '<body>')   # an award without a level name (the artist award) has no metal
    assert '{{' not in text, 'unfilled placeholder'
    return text


# ---------------------------------------------------------------------------------------------------------------------------
# v1.15.0 (owner: "make the award plaque embeddable on other sites, identical to this site, easy to paste"):
# every earned award gets a tiny page in embed/ that holds ONLY the plaque (same markup, same css/style.css, same fonts),
# in two fixed themes (light, dark; the same hidden radio the footer switch uses forces the theme, no script).
# Sites paste an <iframe> that points at it; EMBED.html lists the ready-made code. Rule 8 stays intact: no script anywhere.
def embed_name(fname, theme):
    stem = fname[:-5]
    return f"{stem}.html" if theme == 'light' else f"{stem}-dark.html"


def embed_specs(d):
    """Pages that have an award plaque: the earned track awards, the album award and the artist award (not home, standards, registry)."""
    return [(f, sp) for f, sp in page_specs(d).items() if not sp.get('body') and sp.get('hero')]


def embed_sizes():
    try:
        return json.loads(EMBED_SIZES.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def embed_iframe(d, fname, spec, theme, sizes):
    h = sizes.get(fname, EMBED_H_DEFAULT)
    name = spec['group1'][1][2]
    title = f"CDRA Award: {name}, {spec['NUM']} streams"
    src = d['base_url'] + EMBED_DIR + '/' + public_url(embed_name(fname, theme))
    return (f'<iframe src="{src}" title="{esc(title)}" loading="lazy" '
            f'style="display:block;width:100%;max-width:{EMBED_W}px;height:auto;aspect-ratio:{EMBED_W}/{h};border:0;color-scheme:{theme}"></iframe>')


def render_embed(spec, d, version, theme):
    tpl = EMBED_TPL.read_text(encoding='utf-8')
    S = lambda t: f'<span>{t}</span>'
    ded = ' '.join([S('Presented to'), f"<strong>{esc(d['track']['artist'])}</strong>", S('to commemorate'), S(spec['NUM']), '<span class="nb">all-time</span>', S('streams')]
                   + ([S(f"of “{esc(spec['DED_TRACK'])}”")] if spec['DED_TRACK'] else []))
    pic = _hero_picture(spec['hero'])
    pic = re.sub(r'src="(?!https?:)', 'src="../', pic)   # the page lives in embed/, the pictures in ../images/
    name = spec['group1'][1][2]
    inline = {'VERSION': version, 'THEME': theme, 'TITLE': esc(f"Widget: {spec['TITLE']}"), 'URL': spec['URL'], 'TIER': spec['TIER'], 'CODE': esc(spec.get('CODE', '')),
              'DATE': esc(spec['DATE']), 'NUM': spec['NUM'], 'DEDICATION': ded, 'HERO_PICTURE': pic,
              'LINK_LABEL': esc(f"CDRA Award: {name}, {spec['NUM']} streams. Open the award page")}
    block = [f'              <{t} class="{c}">{esc(x)}</{t}>' for t, c, x in spec['group1']]
    out = []
    for line in tpl.split('\n'):
        if line.strip() == '{{#HERO_GROUP1}}':
            out += block
            continue
        for k, v in inline.items():
            line = line.replace('{{' + k + '}}', v)
        out.append(line)
    text = '\n'.join(out)
    text = text.replace('<body class="embed" data-tier="">', '<body class="embed">')   # the artist award has no metal (same rule as the award pages)
    assert '{{' not in text, 'unfilled placeholder (embed)'
    return text


def render_embed_guide(d, version):
    tpl = EMBED_GUIDE_TPL.read_text(encoding='utf-8')
    sizes = embed_sizes()
    items = []
    for fname, spec in embed_specs(d):
        name = spec['group1'][1][2]
        kind = 'artist' if fname == d['artist_page']['file'] else ('album' if d.get('album') and fname == d['album']['file'] else 'track')
        items.append(f'      <h2>{esc(name)} · {spec["NUM"]} streams</h2>')
        items.append(f'      <p class="embed-hint">{kind.capitalize()} award, {esc(spec["DATE"])}</p>')
        items.append(f'      <div class="embed-demo">{embed_iframe(d, fname, spec, "light", sizes)}</div>')
        for theme in EMBED_THEMES:
            items.append(f'      <h3>{theme.capitalize()} code</h3>')
            items.append(f'      <pre class="embed-code"><code>{esc(embed_iframe(d, fname, spec, theme, sizes))}</code></pre>')
    out = []
    for line in tpl.split('\n'):
        if line.strip() == '{{#EMBED_ITEMS}}':
            out += items
            continue
        out.append(line.replace('{{VERSION}}', version).replace('{{BASE}}', d['base_url']))
    text = '\n'.join(out)
    assert '{{' not in text, 'unfilled placeholder (embed guide)'
    return text


def embed_files(d, version):
    """{relative path: text} for every generated embed file (widget pages + the guide)."""
    files = {}
    for fname, spec in embed_specs(d):
        for theme in EMBED_THEMES:
            files[f'{EMBED_DIR}/{embed_name(fname, theme)}'] = render_embed(spec, d, version, theme)
    specs = page_specs(d)
    for r in d['redirects']:   # v1.16.0: an absorbed award's widget (already pasted on other sites) now shows the award that replaced it
        if r['widget'] and r['to'] in specs:
            for theme in EMBED_THEMES:
                files[f'{EMBED_DIR}/{embed_name(r["file"], theme)}'] = render_embed(specs[r['to']], d, version, theme)
    files['EMBED.html'] = render_embed_guide(d, version)
    return {rel: clean_links(text) for rel, text in files.items()}


def build(check=False):
    version = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    d = load_data()
    template = TEMPLATE.read_text(encoding='utf-8')
    bad = []
    keep = {a['file'] for a in d['awards']}
    moved = {r['file'] for r in d['redirects']}
    for m in d['milestones']:   # recorded but not earned under the current standards: no page, no preview card
        if m['file'] in keep or m['file'] in moved: continue
        for q in (ROOT / m['file'], ROOT / d['og_dir'] / f"og-{m['file'][:-5]}.png"):
            if q.exists():
                bad.append(f'{q.name} (not earned under the standards: remove)')
                if not check: q.unlink()
    # v1.16.0: an absorbed / superseded award keeps its old public address as a tiny static redirect to the award that replaced it (rule 6a);
    # its preview card and story picture are removed (v1.12.0 did this by hand for the old artist award)
    for r in d['redirects']:
        q = ROOT / r['file']
        stub = redirect_stub(d, r)
        if not q.exists() or q.read_text(encoding='utf-8') != stub:
            bad.append(r['file'])
            if not check: q.write_text(stub, encoding='utf-8', newline='\n')
        for oq in (ROOT / d['og_dir'] / f"og-{r['file'][:-5]}.png", ROOT / STORY_DIR / f"{r['file'][:-5]}.png"):
            if oq.exists():
                bad.append(f'{oq.name} (picture of a replaced award: remove)')
                if not check: oq.unlink()
    for fname, spec in page_specs(d).items():
        text = clean_links(render(template, spec, d, version))
        p = ROOT / fname
        cur = p.read_text(encoding='utf-8') if p.exists() else None
        if cur != text:
            bad.append(fname)
            if not check:
                p.write_text(text, encoding='utf-8', newline='\n')
    wanted = embed_files(d, version)   # v1.15.0: the embeddable widget pages and their guide
    for rel, text in wanted.items():
        p = ROOT / rel
        if not check: p.parent.mkdir(exist_ok=True)
        if not p.exists() or p.read_text(encoding='utf-8') != text:
            bad.append(rel)
            if not check: p.write_text(text, encoding='utf-8', newline='\n')
    if (ROOT / EMBED_DIR).is_dir():
        for q in sorted((ROOT / EMBED_DIR).glob('*.html')):
            if f'{EMBED_DIR}/{q.name}' not in wanted:
                bad.append(f'{EMBED_DIR}/{q.name} (no longer an earned award: remove)')
                if not check: q.unlink()
    if sync_style(check):   # v1.13.15: the dark-theme copies in css/style.css follow src/dark.css
        bad.append('css/style.css (dark theme copies differ from src/dark.css)')
    if not check:
        print(f'build_pages: {len(page_specs(d))} pages, {len(bad)} rewritten')
    return bad


if __name__ == '__main__':
    check_only = '--check' in sys.argv
    changed = build(check=check_only)
    if check_only:
        if changed:
            print('build_pages --check: out of sync with src/ (page.html, pages.json, dark.css):', ', '.join(changed))
            print('  fix: python scripts/build_pages.py')
            sys.exit(1)
        print('build_pages --check: OK (all pages match the template)')
