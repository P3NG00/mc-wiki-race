"""Tests extract.py, build.py and diff.py on a small ZIM written here in the shape of mwoffliner's output, so they run
in a few seconds without the real ZIM:

    .venv/bin/python -I tools/wikidata/test.py
"""
from types import SimpleNamespace
import copy, filecmp, os, re, sys, tempfile
from libzim.writer import Creator, Hint, Item, StringProvider

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # for the tools under python -I
from common import Snapshot, load_config, read_data
from extract import extract
import build as build_module
from build import build, graph, render, render_graph
from diff import diff
from report import report

failures = 0


def check(name, ok, extra=''):
    global failures
    print(f'{"PASS" if ok else "FAIL"}  {name}{"  " + str(extra) if extra and not ok else ""}')
    failures += not ok


def page(title, ns, content, cats=(), hidden=()):
    cl = ''.join(f'<li><a href="Category%3A{c.replace(" ", "_")}" title="Category:{c}">{c}</a></li>' for c in cats)
    hl = ''.join(f'<li>{c}</li>' for c in hidden)
    return (f'<!DOCTYPE html><html><head><title>{title}</title></head>'
            f'<body class="mediawiki ns-{ns} page-{title.replace(" ", "_")}"><div id="content"><h1>{title}</h1>'
            f'<a href="./Main_Page">header link</a>'
            f'<div class="mw-content-ltr mw-parser-output">{content}</div>'
            f'<div id="catlinks" class="catlinks"><div id="mw-normal-catlinks">Categories: <ul>{cl}</ul></div>'
            f'<div id="mw-hidden-catlinks">Hidden categories: <ul>{hl}</ul></div></div>'
            f'<div class="zim-footer"><a class="external text" href="https://minecraft.wiki/w/?title=X">Minecraft Wiki</a></div>'
            f'</div></body></html>')


NAVBOX = ('<table class="navbox hlist collapsible"><tr><td><a href="Creeper">Creeper</a>'
          '<table class="navbox-inner"><tr><td><a href="Block">Block</a></td></tr></table>'
          '<a href="Diamond_Pickaxe">again in a navbox</a></td></tr></table>')
# An advancement's list of what it asks for, folded, with divs inside it, and a link after it that is the page's again.
REQUIRED = ('<table class="wikitable"><tr><td>Kill one of these: <div class="collapsible collapsed"><div class="hlist searchaux">'
            '<ul><li><div class="nowrap"><a href="Creeper">Creeper</a></div></li></ul></div></div> <a href="Breaking">after it</a></td></tr></table>')
# What a page hides and what it shows. The breaking-time calculator's options (a hidden row the wiki's calculator gadget
# shows, which the game's frame runs) count, but not a cell inside them hidden on its own, nor what stands in for the
# gadget without JavaScript, nor a block editors hid, nor a hidden image, which has no end tag, so the links after it count.
HIDDEN = ('<table class="wikitable"><tr><td>0.1</td></tr><tr class="calculatorgadget-enabled" style="display:none"><th><a href="Haste">Haste</a></th>'
          '<td style="display: none"><div><a href="Creeper">Creeper</a></div></td></tr></table><span class="calculatorgadget-fallback"><a href="Block">x</a></span>'
          '<div style="display:none"><div><a href="Creeper">x</a></div></div><img style="display:none" src="x.png">')
# A navbox both its pages carry, each showing itself as plain text, as mwoffliner does: build.py stores it once.
family = lambda own: '<table class="navbox"><tr><td>' + ' '.join(
    f'<b>{t}</b>' if t == own else f'<a href="{t.replace(" ", "_")}">{t}</a>' for t in ('Charcoal', 'Iron Ingot')) + '</td></tr></table>'
PAGES = {
    'Diamond': (0, '<p><a href="Diamond_Pickaxe">pickaxe</a>, <a href="Iron_ingot#Uses">ingot</a> (a redirect), '
                   '<a href="Tutorial%3AMining">tutorial</a>, <a href="#Obtaining">same page</a>, '
                   '<a href="https://example.com/">external</a>, <a class="new" href="Nope">red link</a>, '
                   '<a href="Diamond">itself</a>, <a href="Village_%26_Pillage">encoded</a>, <a href="Village_&amp;_Pillage">escaped</a></p>'
                   '<span style="display:none"><a href="Block">hidden above the heading</a></span>'
                   '<div class="mw-heading mw-heading2"><h2 id="Obtaining">Obtaining</h2></div>' +
                   HIDDEN + '<map><area href="Breaking" shape="rect"></map>' + REQUIRED + NAVBOX, ['Items'], ['Pages with sound tables']),
    'Diamond Pickaxe': (0, '<a href="Diamond">diamond</a> <a href="Block">block</a>', ['Items', 'Tools']),
    'Creeper': (0, '<a href="Diamond">diamond</a> <a href="Dungeons%3ACreeper">in Dungeons</a> <a href="1.0">a version</a>',
                ['Hostile mobs', 'Entities']),
    'Iron Ingot': (0, '<a href="Diamond">diamond</a>' + family('Iron Ingot'), ['Items']),
    'Block': (0, '<a href="Diamond">diamond</a>', []),
    'Breaking': (0, '<a href="Block">block</a>', []),
    'Village & Pillage': (0, '', []),
    'Minecraft: Story Mode': (0, '<a href="Diamond">diamond</a>', []),
    'Ankle Monitor': (0, '<a href="Diamond">diamond</a>', ['Items', 'Joke features']),
    'Diamond (disambiguation)': (0, '<a href="Diamond">diamond</a>', ['Disambiguation pages']),
    'Diamond Pickaxe/Render': (0, '<a href="../Diamond">diamond</a> <a href="Old">sibling</a>', ['Items']),
    'Diamond Pickaxe/Old': (0, '', ['Items']),
    'Tutorial:Mining': (10010, '<a href="Diamond">diamond</a> <a href="Creeper">creeper</a>', []),
    # One page in each Content family, and a page only in the broad Education category, which stays in the pool.
    'Rose': (0, '', ['Items', 'Removed features']),
    'Frostgate': (0, '', ['Items', 'Fictional mods']),
    'Balloon': (0, '', ['Items', 'Minecraft Education', 'Minecraft Education items']),
    'Charcoal': (0, family('Charcoal'), ['Items', 'Minecraft Education']),
    'Oak Slab': (0, '', ['Items', 'Slabs']),
    'Breeding': (0, '', ['Gameplay']),
    'Dirt (Minecraft 4k)': (0, '', ['Items', 'Minecraft 4k']),
    # An add-on's item, not content as an article, but content as a spin-off's page.
    'Pocket Jukebox': (0, '', ['Items', 'Add-on items']),
    'Dungeons:Jukebox': (10000, '', ['Add-on items']),
    # Version pages, left out: one by a category ending in " versions", one by a version category, and a subpage. A
    # page in a family stays, though it is in a version category too.
    'Java Edition 1.0': (0, '<a href="Diamond">diamond</a> <a href="Creeper">creeper</a>', ['Java Edition versions']),
    'Bedrock Edition exclusive features': (0, '<a href="Diamond">diamond</a>', ['Versions']),
    'Java Edition removed features': (0, '', ['Removed features', 'Versions']),
    'Java Edition 1.0/Notes': (0, '<a href="Diamond">diamond</a>', []),
    # A list page, left out though it is in a family, with its subpage.
    'Creative inventory': (0, '<a href="Diamond">diamond</a> <a href="Creeper">creeper</a>', ['Gameplay']),
    'Creative inventory/Old': (0, '', ['History']),
    # A spin-off: its pages link to articles (which don't count) and to each other (which do), and a version page.
    'Dungeons:Creeper': (10000, '<a href="Diamond">diamond</a> <a href="Dungeons%3AArch_Illager">arch illager</a>', ['Minecraft Dungeons entities']),
    'Dungeons:Arch Illager': (10000, '', ['Minecraft Dungeons entities']),
    'Dungeons:1.0.5.0': (10000, '<a href="Dungeons%3ACreeper">creeper</a>', ['Minecraft Dungeons versions']),
    'Category:Items': (14, '<a href="Diamond">diamond</a>', []),
}
# A redirect to a version page that a page links to, and one nothing links to.
REDIRECTS = {'Blocks': 'Block', 'Iron ingot': 'Iron Ingot', '1.0': 'Java Edition 1.0', 'JE 1.0': 'Java Edition 1.0', 'Creative menu': 'Creative inventory'}
# mwoffliner writes a redirect to a section as a forwarding page, with a link relative to its own path.
SECTION_REDIRECTS = {'Mining': './Breaking#Speed', 'Breaking/Mining': '../Breaking#Speed'}


class Html(Item):
    def __init__(self, path, title, html):
        super().__init__()
        self.path, self.title, self.html = path, title, html

    def get_path(self): return self.path
    def get_title(self): return self.title
    def get_mimetype(self): return 'text/html'
    def get_contentprovider(self): return StringProvider(self.html)
    def get_hints(self): return {Hint.FRONT_ARTICLE: True}


def write_zim(path):
    with Creator(path).config_indexing(False, 'eng').config_verbose(False) as c:
        c.set_mainpath('Diamond')
        for k, v in {'Name': 'minecraft.wiki_en_all', 'Date': '2026-08-21', 'Scraper': 'mwoffliner test', 'Source': 'minecraft.wiki',
                     'Title': 'Test', 'Language': 'eng', 'Creator': 'test', 'Publisher': 'test', 'Description': 'test'}.items():
            c.add_metadata(k, v)
        for title, (ns, content, *cats) in PAGES.items():
            c.add_item(Html(title.replace(' ', '_'), title, page(title, ns, content, *cats)))
        for title, to in SECTION_REDIRECTS.items():
            c.add_item(Html(title, title, f'<html><head><title>{title}</title><meta http-equiv="refresh" content="0;URL=\'{to}\'" /></head>'
                                          f'<body><a href="{to}">{title}</a></body></html>'))
        for title, to in REDIRECTS.items():
            c.add_redirection(title.replace(' ', '_'), title, to.replace(' ', '_'), {Hint.FRONT_ARTICLE: True})


# Every Deep cuts share of the one item linked well enough to be a target (Diamond), as a third would round to nothing.
CONFIG = {**load_config(), 'topics': {'items': ['Items', 'Tools'], 'mobs': ['Hostile mobs']}, 'hubs': ['Block', 'Breaking'],
          'core_namespaces': ['Special', 'File', 'Category'], 'spinoffs': ['Dungeons'], 'deep_cuts_share': 1,
          # The config's categories and titles cut down to the fixture's, since the build stops on one it doesn't have.
          'families': {'joke': ['Joke features'], 'removed': ['Removed features'], 'education': ['Minecraft Education items'],
                       'fiction': ['Fictional mods'], 'variants': ['Slabs'], 'mechanics': ['Gameplay']},
          'not_content_categories': ['Minecraft 4k'], 'not_content_article_categories': ['Add-on items'], 'not_content_titles': ['Village & Pillage'], 'disambiguation_categories': ['Disambiguation pages'],
          'version_categories': ['Versions'], 'list_titles': ['Creative inventory'],
          'kinds': {'Items': {'label': 'an item', 'members': ['Diamond', 'Charcoal'], 'also': ['Ankle Monitor']}}}
build_module.MIN_KIND = 1   # the fixture's kind lists only two pages

with tempfile.TemporaryDirectory() as tmp:
    zim = os.path.join(tmp, 'test.zim')
    write_zim(zim)
    snap_path, again = os.path.join(tmp, 'a.jsonl.gz'), os.path.join(tmp, 'b.jsonl.gz')
    meta, _, _ = extract(zim, snap_path)
    extract(zim, again)
    check('extracting twice gives the same bytes', filecmp.cmp(snap_path, again, shallow=False))
    check('the snapshot keeps the ZIM date and checksum', meta['date'] == '2026-08-21' and len(meta['sha256']) == 64, meta)

    snap = Snapshot(snap_path)
    d = snap.pages['Diamond']
    check('links outside navboxes, image maps and what the calculator gadget shows included, the page header and what the page hides left out',
          d['body'] == ['Breaking', 'Diamond', 'Diamond Pickaxe', 'Haste', 'Iron ingot', 'Tutorial:Mining', 'Village & Pillage'], d['body'])
    check('links in navboxes, nested tables included, and in a requirement list up to its end', d['nav'] == ['Block', 'Creeper', 'Diamond Pickaxe'], d['nav'])
    check('links above the first heading, outside navboxes and not hidden, or the whole page with no heading',
          d['lead'] == ['Diamond', 'Diamond Pickaxe', 'Iron ingot', 'Tutorial:Mining', 'Village & Pillage']
          and snap.pages['Iron Ingot']['lead'] == ['Diamond'], (d['lead'], snap.pages['Iron Ingot']['lead']))
    check('visible categories only', d['cats'] == ['Items'], d['cats'])
    check('namespaces from body classes, not from colons in titles', snap.namespaces == {14: 'Category', 10000: 'Dungeons', 10010: 'Tutorial'},
          snap.namespaces)
    check('a section redirect page is a redirect', snap.redirects.get('Mining') == 'Breaking' and 'Mining' not in snap.pages)
    check('links and section redirects on a subpage are relative to it',
          snap.pages['Diamond Pickaxe/Render']['body'] == ['Diamond', 'Diamond Pickaxe/Old'] and snap.redirects.get('Breaking/Mining') == 'Breaking',
          (snap.pages['Diamond Pickaxe/Render']['body'], snap.redirects.get('Breaking/Mining')))
    check('redirects resolve', snap.resolve('Iron ingot') == 'Iron Ingot' and snap.resolve('Diamond') == 'Diamond')
    # libzim drops looping redirects when writing, so this one is made up.
    looped = copy.copy(snap)
    looped.redirects = {**snap.redirects, 'Loop A': 'Loop B', 'Loop B': 'Loop A'}
    check('a redirect loop resolves to nothing', looped.resolve('Loop A') is None)

    data, sizes = build(snap, CONFIG)
    rows = {r[0]: r for r in data['articles']}
    left = ['Java Edition 1.0', 'Bedrock Edition exclusive features', 'Dungeons:1.0.5.0', 'Java Edition 1.0/Notes', 'Creative inventory',
            'Creative inventory/Old']
    check('every article and spin-off page is listed but the left-out pages, and nothing else',
          sorted(rows) == sorted(t for t, (ns, *_) in PAGES.items() if ns in (0, 10000) and t not in left), sorted(rows))
    check('version and list pages, their subpages and the redirects to them that pages link to', data['left_out'] == sorted([*left, '1.0', 'Creative menu']),
          data['left_out'])
    # Minecraft Dungeons versions holds only a left-out page, which the config's check has to find all the same.
    dungeons_versions = {**CONFIG, 'version_categories': ['Versions', 'Minecraft Dungeons versions']}
    check('building again from the same snapshot gives the same', build(snap, CONFIG)[0] == data
          and build(snap, dungeons_versions)[0] == build(Snapshot(again), dungeons_versions)[0])
    check('the pool leaves out subpages, disambiguation pages, non-content pages and Content families',
          all(rows[t][3] == '' for t in ('Diamond Pickaxe/Render', 'Diamond (disambiguation)', 'Dirt (Minecraft 4k)', 'Ankle Monitor', 'Rose',
                                         'Frostgate', 'Balloon', 'Oak Slab', 'Breeding', 'Pocket Jukebox')), sorted(rows))
    check('Content families by category, Education by its exact categories only',
          [rows[t][4] for t in ('Ankle Monitor', 'Rose', 'Java Edition removed features', 'Balloon', 'Frostgate', 'Oak Slab', 'Breeding',
                                'Dirt (Minecraft 4k)', 'Diamond Pickaxe/Render')]
          == [['joke'], ['removed'], ['removed'], ['education'], ['fiction'], ['variants'], ['mechanics'], [], []] and rows['Charcoal'][3:5] == ['items', []],
          [rows[t][3:] for t in ('Ankle Monitor', 'Rose', 'Balloon', 'Frostgate', 'Oak Slab', 'Breeding', 'Charcoal')])
    check('spin-off pages are content of their spin-off, add-on items too',
          [rows[t][4] for t in ('Dungeons:Creeper', 'Dungeons:Arch Illager', 'Dungeons:Jukebox')] == [['Dungeons'], ['Dungeons'], ['Dungeons']]
          and data['spinoffs'] == {'Dungeons': 10000} and data['families'] == list(CONFIG['families']))
    # Dungeons:Creeper: from Creeper; not from Dungeons:1.0.5.0, a version page.
    check('a spin-off page counts links from articles and its own namespace',
          rows['Dungeons:Creeper'][1:3] == [1, 1] and rows['Dungeons:Arch Illager'][1:3] == [1, 1], (rows['Dungeons:Creeper'], rows['Dungeons:Arch Illager']))
    check('an article with a colon in its title is still an article', 'Minecraft: Story Mode' in rows)
    # Diamond: linked from Diamond Pickaxe, Creeper, Iron Ingot, Block and Minecraft: Story Mode, plus the subpage,
    # disambiguation page and joke article, which are articles even if rolls skip them. Not from Tutorial:Mining or
    # Dungeons:Creeper, which are in other namespaces, nor from the left-out pages.
    check('links counted per article, through redirects', rows['Diamond'][1:3] == [8, 8], rows['Diamond'])
    check('navbox-only links counted apart', rows['Creeper'][1:3] == [1, 0] and rows['Diamond Pickaxe'][1:3] == [1, 1],
          (rows['Creeper'], rows['Diamond Pickaxe']))
    # Iron Ingot: from Diamond through a redirect, and from Charcoal's navbox.
    check('a link through a redirect counts', rows['Iron Ingot'][1:3] == [2, 1], rows['Iron Ingot'])
    check('a topic per pool article, the first in config order', [rows[t][3] for t in ('Diamond Pickaxe', 'Creeper', 'Block')] == ['items', 'mobs', ''])
    # Popular is the best-linked 30% of the five in the pool (rounded to 2: Diamond, then Iron Ingot before Diamond Pickaxe
    # on a tie, by title); Deep cuts, at a share of 1 here, every item linked well enough to be a target.
    check('tiers: Popular and Deep cuts', {t: r[5] for t, r in rows.items() if r[5]} == {'Diamond': ['popular', 'deep'], 'Iron Ingot': ['popular']},
          {t: r[5] for t, r in rows.items() if r[5]})
    check('sizes', sizes == {'items': 4, 'mobs': 1, 'popular': 2, 'deep': 1, 'joke': 1, 'removed': 2, 'education': 1, 'fiction': 1,
                             'variants': 1, 'mechanics': 1, 'Dungeons': 3}, sizes)
    check('namespaces: core, then the ZIM\'s with their talk namespaces',
          data['namespaces'] == ['Special', 'File', 'Category', 'Category talk', 'Dungeons', 'Dungeons talk', 'Tutorial', 'Tutorial talk'],
          data['namespaces'])
    check('hubs and redirects to them, sections included',
          data['hubs'] == {'Block': 'Block', 'Blocks': 'Block', 'Breaking': 'Breaking', 'Breaking/Mining': 'Breaking', 'Mining': 'Breaking'},
          data['hubs'])

    # The fixed lists as they stand, sorted, Charcoal in it however little it is linked, and Diamond Pickaxe, in the category, not.
    check('Scavenger kinds: exactly the config\'s lists, whatever the categories say',
          data['kinds'] == {'Items': {'label': 'an item', 'topic': 'items', 'members': ['Charcoal', 'Diamond'], 'also': ['Ankle Monitor']}}, data['kinds'])
    no_also = build(snap, {**CONFIG, 'kinds': {'Items': {'label': 'an item', 'members': ['Diamond']}}})[0]['kinds']
    check('a kind with no also pages has no also in the data', 'also' not in no_also['Items'], no_also)
    stops = lambda kinds: build(snap, {**CONFIG, 'kinds': kinds})
    try:
        stops({'Items': {'label': 'an item', 'members': ['Nope', 'Iron ingot', 'Mining', 'Creative inventory', 'Diamond'], 'also': ['Nada']}})
        check('a kind with a member that is no longer an article stops the build', False)
    except SystemExit as e:
        check('a kind with a member that is no longer an article stops the build', all(m in str(e) for m in (
            'Items: member that is no longer an article: Nope', 'Items: member that is no longer an article: Iron ingot (now a redirect to Iron Ingot)',
            'Items: member that is no longer an article: Creative inventory (now left out)',
            'Items: also page that is no longer an article: Nada')), e)
    try:
        stops({'Items': {'label': 'an item', 'members': ['Diamond', 'Ankle Monitor', 'Dirt (Minecraft 4k)', 'Pocket Jukebox'], 'also': ['Charcoal']}})
        check('a member in a Content family or not game content, and an also page in none, stop the build', False)
    except SystemExit as e:
        check('a member in a Content family or not game content, and an also page in none, stop the build', all(m in str(e) for m in (
            'Items: member in a Content family: Ankle Monitor', 'Items: also page in no Content family: Charcoal',
            'Items: member that isn\'t game content: Dirt (Minecraft 4k)', 'Items: member that isn\'t game content: Pocket Jukebox')), e)
    try:
        stops({'Items': {'label': 'an item', 'members': ['Ankle Monitor'], 'also': ['Ankle Monitor']}})
        check('a page on both a kind\'s members and its also stops the build', False)
    except SystemExit as e:
        check('a page on both a kind\'s members and its also stops the build', 'Items: on both members and also: Ankle Monitor' in str(e), e)
    check('the list pages alone, with their subpages and every redirect, linked or not', data['list_pages'] == ['Creative inventory', 'Creative inventory/Old', 'Creative menu'], data['list_pages'])
    pages_changed = build(Snapshot(again), {**CONFIG, 'list_titles': ['Creative inventory', 'Diamond Pickaxe']})[0]   # a build leaves pages out of its snapshot
    check('the data\'s sha256 goes by the ZIM and the pages, so a page list from the same ZIM changing changes it',
          len(data['sha256']) == 64 and data['sha256'] != meta['sha256'] and pages_changed['sha256'] != data['sha256'] and build(Snapshot(again), CONFIG)[0]['sha256'] == data['sha256'], pages_changed['sha256'])
    check('the pattern for version titles reaches the data', data['version_title'] == CONFIG['version_title'], data.get('version_title'))
    for pattern, says in (('^Diamond$', 'page in the data: Diamond'), ('^Iron ingot$', 'redirect to Iron Ingot that a page links to: Iron ingot')):
        try:
            build(snap, {**CONFIG, 'version_title': pattern})
            check(f'a pattern for version titles that takes a {says.split(":")[0]} stops the build', False)
        except SystemExit as e:
            check(f'a pattern for version titles that takes a {says.split(":")[0]} stops the build', says in str(e), e)
    kept = SimpleNamespace(pages={'JE 1.0/Old': {'body': ['Then/Linked'], 'nav': []}, 'Other': {'body': [], 'nav': []}}, redirects={'Then/Linked': 'Other', 'Then/Unlinked': 'Other'}, resolve=lambda t: 'Other')
    check('a page, and a redirect to one that a page links to, under a left-out title are kept', build_module.kept_titles(kept, CONFIG, ['JE 1.0', 'Then']) == ['JE 1.0/Old', 'Then/Linked'],
          build_module.kept_titles(kept, CONFIG, ['JE 1.0', 'Then']))
    try:
        stops({'Hostile mobs': {'label': 'a hostile mob', 'members': []}})
        check('a kind with too few members stops the build', False)
    except SystemExit as e:
        check('a kind with too few members stops the build', 'Hostile mobs: 0 members' in str(e), e)
    try:
        build(snap, {**CONFIG, 'families': {**CONFIG['families'], 'fiction': ['Fictional mods', 'Book objects']},
                     'not_content_titles': ['Village & Pillage', 'Iron ingot', 'Drinks'], 'list_titles': ['Creative inventory', 'Blocks']})
        check('a category no page is in and a not-content or list title that is gone or now redirects stop the build', False)
    except SystemExit as e:
        check('a category no page is in and a not-content or list title that is gone or now redirects stop the build',
              str(e).split('\n  ')[1:] == ['category no page is in: Book objects',
                                           'not-content title that is no longer an article: Iron ingot (now a redirect to Iron Ingot)',
                                           'not-content title that is no longer an article: Drinks',
                                           'list title that is no longer an article: Blocks (now a redirect to Block)'], e)

    text = report(snap, CONFIG, 20)
    check('the report runs, with its topics, kinds, pool definitions and designs',
          all(h in text for h in ('## Topics', '## Scavenger kinds', '- **Items:** Charcoal, Diamond', 'Also counts, though par doesn\'t go by them: Ankle Monitor', 'In the category, not listed: Diamond Pickaxe, Dirt (Minecraft 4k), Iron Ingot', '## Pool definitions', '## Pool designs',
                                  '| Everyday, any pair |', 'Dead ends')), text[:400])

    gone = report(snap, {**CONFIG, 'kinds': {'Renamed': {'label': 'an item', 'members': ['Diamond']}}}, 20)
    check('the report says when no page is in a kind\'s category any more', 'No page is in a category of this name any more' in gone, gone[:400])

    out = os.path.join(tmp, 'wiki-data.js')
    with open(out, 'w', encoding='utf-8') as f:
        f.write(render(data))
    check('rendering is stable and reads back', render(build(Snapshot(again), CONFIG)[0]) == render(data) and read_data(out) == data)

    links, boxes, carries, lead = graph(snap, data)
    number = {r[0]: n for n, r in enumerate(data['articles'])}
    names = lambda ids: [data['articles'][n][0] for n in ids]
    check('the graph: links outside navboxes by page number, through redirects, other namespaces left out',
          names(links[number['Diamond']]) == ['Breaking', 'Diamond Pickaxe', 'Iron Ingot', 'Village & Pillage'], names(links[number['Diamond']]))
    check('the graph: a navbox two pages carry is stored once, with both',
          carries[number['Charcoal']] == carries[number['Iron Ingot']] and [names(boxes[b]) for b in carries[number['Charcoal']]] == [['Charcoal', 'Iron Ingot']]
          and [names(boxes[b]) for b in carries[number['Diamond']]] == [['Block', 'Creeper', 'Diamond', 'Diamond Pickaxe'], ['Creeper', 'Diamond']], [names(b) for b in boxes])
    check('the graph: links above the first heading by page number', names(lead[number['Diamond']]) == ['Diamond Pickaxe', 'Iron Ingot', 'Village & Pillage'],
          names(lead[number['Diamond']]))
    graph_files = render_graph(data, links, boxes, carries, lead)
    check('the graph files are stable and carry the snapshot\'s sha256', render_graph(data, *graph(Snapshot(again), data)) == graph_files
          and all(f'"sha256": "{data["sha256"]}"' in text for text in graph_files) and 'const WIKI_LINKS = {' in graph_files[0]
          and 'const WIKI_NAVBOXES = {' in graph_files[1] and 'const WIKI_LEAD = {' in graph_files[2])

    newer = copy.deepcopy(data)
    newer['snapshot'] = '2026-11-21'
    newer['articles'] = [r for r in newer['articles'] if r[0] != 'Creeper'] + [['Copper Golem', 40, 30, 'mobs', [], []]]
    newer['articles'][[r[0] for r in newer['articles']].index('Diamond')][2] = 30
    newer['hubs'].pop('Mining')
    newer['left_out'].remove('1.0')
    newer['list_pages'] = [*newer['list_pages'], 'Brand new list']
    newer['version_title'] = '^Newer'
    newer['kinds']['Items'].update(members=['Diamond', 'Diamond Pickaxe'], also=['Ankle Monitor'])
    report = diff(data, newer, min_links=5)
    check('diff lists added and removed articles, category and kind moves, link changes, hubs and left-out pages',
          all(s in report for s in ('2026-08-21', '2026-11-21', 'added (1): Copper Golem', 'removed (1): Creeper',
                                    'mobs: 1 → 1', 'Kind Items: 3 → 3\n  joined: Diamond Pickaxe\n  left: Charcoal', 'Diamond: 8 → 30', 'List pages: +Brand new list; −none', '→ ^Newer', 'Hubs: +none; −Mining', 'Left out: +none; −1.0')), report)

# The game labels every topic and family the data names; a key without a label stops the page from loading.
game = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'index.html'), encoding='utf-8').read()
labels = lambda name: set(re.findall(r'^  (\w+): \{ label:', game[game.index(f'const {name} = {{'):].split('\n};')[0], re.M))
real = load_config()
check('index.html labels every topic and family in config.json',
      set(real['topics']) <= labels('TOPICS') and set(real['families']) <= labels('FAMILIES'), (labels('TOPICS'), labels('FAMILIES')))

print('all passed' if not failures else f'{failures} failed')
sys.exit(1 if failures else 0)
