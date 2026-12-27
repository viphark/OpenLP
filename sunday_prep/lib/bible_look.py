"""
How Bible passages look on the projector, and the slides they are made of.

A passage from the Abundant Life Bible window becomes one OpenLP service item whose slides use a few hidden
formatting tags of our own ({alb}, {alen}, {alkm}, {aln}, {alref}). Their HTML carries the look chosen on the Live
screen (fonts for English and Khmer, sizes, colours, stacked or side by side), so changing the look re-draws every
passage already in the service. The items use a theme of their own ("Abundant Life Bible"), made from the service's
default theme with the chosen text size, colour, alignment and background.

The fonts (Inter for English; Kantumruy Pro, Noto Sans Khmer, Battambang or Hanuman for Khmer) ship with the plugin
and are handed to OpenLP's screens as they load, so nothing has to be installed on the computer.
"""
import base64
import copy
import hashlib
import html
import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

FILES = Path(__file__).resolve().parent.parent / 'live'
THEME_NAME = 'Abundant Life Bible'
LOOK_KEY = 'sunday_prep/bible look'
LOOKS_KEY = 'sunday_prep/bible looks'  # saved looks by name, for passages that shouldn't have the usual one
ABBR_KEY = 'sunday_prep/bible abbreviations'
DATA_KEY = 'sunday_prep_bible'

ENGLISH_FONTS = ['Inter', 'Helvetica Neue', 'Arial', 'Georgia', 'Times New Roman', 'Verdana']
KHMER_FONTS = ['Kantumruy Pro', 'Noto Sans Khmer', 'Battambang', 'Hanuman']
BUNDLED = {  # family -> [(weight, file)]
    'Inter': [(400, 'inter-latin-400-normal.woff2'), (600, 'inter-latin-600-normal.woff2'),
              (700, 'inter-latin-700-normal.woff2'), (800, 'inter-latin-800-normal.woff2')],
    'Kantumruy Pro': [(400, 'kantumruy-pro-khmer-400-normal.woff2'), (700, 'kantumruy-pro-khmer-700-normal.woff2')],
    'Noto Sans Khmer': [(400, 'noto-sans-khmer-khmer-400-normal.woff2'),
                        (700, 'noto-sans-khmer-khmer-700-normal.woff2')],
    'Battambang': [(400, 'battambang-khmer-400-normal.woff2'), (700, 'battambang-khmer-700-normal.woff2')],
    'Hanuman': [(400, 'hanuman-khmer-400-normal.woff2'), (700, 'hanuman-khmer-700-normal.woff2')],
}
# what the computer may already have, after the chosen font
KHMER_FALLBACK = "'Khmer Sangam MN', 'Khmer MN', 'Khmer OS System', 'Leelawadee UI', 'Noto Sans Khmer', sans-serif"
ENGLISH_FALLBACK = "'Helvetica Neue', Arial, sans-serif"

DEFAULT_LOOK = {
    'en_font': 'Inter', 'en_weight': 600, 'caps': False,
    'km_font': 'Kantumruy Pro', 'km_weight': 400, 'km_scale': 90, 'km_digits': True,
    'size': 54, 'line': 130,
    'align': 'center', 'valign': 'middle',
    'color': '#ffffff', 'number_color': '#f2c14e', 'numbers': True,
    'background': 'theme', 'bg_color': '#101820', 'bg_image': '',
    'highlight_color': '#ffe066',
    'shadow': True,
    'reference': 'footer',  # footer, slide or off
    'ref_place': 'below',  # on each slide: below or above the words
    'ref_scale': 50, 'ref_color': '#ffffff',
    'verse_lines': False,  # each verse starts on its own line
    'layout': 'stacked',  # stacked or side
    'order': 'en',  # which language comes first: en or km
}
CHOICES = {
    'en_font': None, 'km_font': None,  # any name; checked for safe characters
    'en_weight': (400, 500, 600, 700, 800), 'km_weight': (400, 700),
    'align': ('left', 'center', 'right', 'justify'), 'valign': ('top', 'middle', 'bottom'),
    'background': ('theme', 'color', 'image'), 'ref_place': ('below', 'above'), 'reference': ('footer', 'slide', 'off'),
    'layout': ('stacked', 'side'), 'order': ('en', 'km'),
}
RANGES = {'size': (20, 120), 'line': (90, 200), 'km_scale': (60, 140), 'ref_scale': (25, 100)}

KNOWN_ABBR = {
    'english standard version': 'ESV', 'new international version': 'NIV', 'king james version': 'KJV',
    'authorized version': 'KJV', 'new king james version': 'NKJV', 'new living translation': 'NLT',
    'the message': 'MSG', 'new american standard bible': 'NASB', 'christian standard bible': 'CSB',
    'holman christian standard bible': 'HCSB', 'world english bible': 'WEB', 'berean standard bible': 'BSB',
    'berean study bible': 'BSB', 'amplified bible': 'AMP', 'good news translation': 'GNT',
    'good news bible': 'GNB', 'revised standard version': 'RSV', 'new revised standard version': 'NRSV',
    'american standard version': 'ASV', 'new english translation': 'NET', 'legacy standard bible': 'LSB',
    'contemporary english version': 'CEV', 'new century version': 'NCV', 'easy-to-read version': 'ERV',
    "young's literal translation": "YLT", "today's new international version": "TNIV",
    'darby translation': 'DARBY', 'douay-rheims bible': 'DRA',
    'khmer standard version': 'KSV', 'khmer christian bible': 'KCB', 'khmer old version': 'KHOV',
    'khmer bible': 'KHOV', 'khmer new testament': 'KNT',
}
SMALL_WORDS = {'the', 'of', 'and', 'a', 'an', 'in', 'to', 'bible', 'version', 'translation'}

KHMER = re.compile('[ក-៿᧠-᧿]')
KHMER_DIGITS = str.maketrans('0123456789', '០១២៣៤៥៦៧៨៩')
TAGS = ('alb', 'albs', 'alen', 'alkm', 'aln', 'alref', 'alhl', 'albd', 'alit', 'alul')
# a saved look has its own set of the same tags, told apart by the end of their names: {albx1a2b3c}
OUR_TAG = re.compile(r'^(?:' + '|'.join(TAGS) + r')(?:x[0-9a-f]{6})?$')


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _settings():
    return _registry().get('settings')


# ----- the look ------------------------------------------------------------------------------------------------

def _colour(value, fallback):
    value = str(value or '').strip()
    return value.lower() if re.fullmatch(r'#[0-9a-fA-F]{6}', value) else fallback


def _font_name(value, fallback):
    value = str(value or '').strip()
    return value if value and len(value) <= 60 and re.fullmatch(r"[\w .\-]+", value) else fallback


def clean_look(given):
    """A complete, safe look from whatever was sent (unknown keys dropped, bad values back to the default)."""
    look = dict(DEFAULT_LOOK)
    given = given if isinstance(given, dict) else {}
    for key, default in DEFAULT_LOOK.items():
        if key not in given:
            continue
        value = given[key]
        try:
            if key in ('en_font', 'km_font'):
                look[key] = _font_name(value, default)
            elif key == 'bg_image':
                look[key] = str(value or '')[:1000]
            elif key in ('color', 'number_color', 'bg_color', 'highlight_color', 'ref_color'):
                look[key] = _colour(value, default)
            elif isinstance(default, bool):
                look[key] = bool(value)
            elif key in RANGES:
                low, high = RANGES[key]
                look[key] = max(low, min(high, int(value)))
            elif CHOICES.get(key):
                choice = int(value) if isinstance(default, int) else str(value)
                look[key] = choice if choice in CHOICES[key] else default
        except (TypeError, ValueError):
            look[key] = default
    return look


def _stored(key):
    """A dict saved in OpenLP's settings (which hands back text starting with "{" already read as a dict)."""
    value = _settings().value(key)
    if isinstance(value, dict):
        return value
    try:
        value = json.loads(value or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def load_look():
    return clean_look(_stored(LOOK_KEY))


def save_look(look):
    look = clean_look(look)
    _settings().setValue(LOOK_KEY, json.dumps(look))
    return look


def saved_looks():
    """{name: look} of the looks saved for some passages (a psalm reading, a memory verse)."""
    return {str(name): clean_look(look) for name, look in _stored(LOOKS_KEY).items()}


def look_name(name):
    return ' '.join(re.sub(r'[\\/:*?"<>|{}]', ' ', str(name or '')).split())[:40]


def save_named_look(name, look):
    """Save a look under a name (or change it): passages already using it follow."""
    name = look_name(name)
    if not name:
        raise ValueError('give the look a name')
    looks = saved_looks()
    same = next((n for n in looks if n.lower() == name.lower()), name)
    looks[same] = clean_look(look)
    _settings().setValue(LOOKS_KEY, json.dumps(looks))
    install_tags()
    make_theme(looks[same], theme_of(same))
    items = [i for i in our_items() if i.data_string[DATA_KEY].get('look_name') == same]
    for item in items:
        item.data_string[DATA_KEY]['look'] = dict(looks[same])  # the copy that goes along in the service file
        fill_item(item)
    if items:
        _registry().get('service_manager').set_modified()
        refresh_items(items)
    return same


def delete_named_look(name):
    """Forget a saved look; passages using it go back to the usual one."""
    looks = saved_looks()
    if name not in looks:
        return False
    del looks[name]
    _settings().setValue(LOOKS_KEY, json.dumps(looks))
    items = [i for i in our_items() if i.data_string[DATA_KEY].get('look_name') == name]
    for item in items:
        use_look(item, None)
    _visiting.pop(name, None)
    install_tags()
    if items:
        refresh_items(items)
    return True


# looks that came in with a service made on another computer (the look is saved with the passage)
_visiting = {}


def named_look(name):
    """The look with this name, or None."""
    return saved_looks().get(name) or _visiting.get(name) if name else None


def suffix_of(name):
    """What a saved look's tags end with: 'x' and six hex digits from its name ('' for the usual look)."""
    return 'x' + hashlib.md5(str(name).lower().encode('utf-8')).hexdigest()[:6] if name else ''


def theme_of(name):
    return f'{THEME_NAME} - {name}' if name else THEME_NAME


def use_look(item, name):
    """Give a passage one of the saved looks (None: the usual one)."""
    data = item.data_string[DATA_KEY]
    look = named_look(name)
    if look is None:
        name = None
        data.pop('look_name', None)
        data.pop('look', None)
    else:
        data['look_name'], data['look'] = name, look
    item.theme = theme_of(name)
    fill_item(item)


def _stack(name, fallback):
    return "'{}', {}".format(name.replace("'", ''), fallback)


def tag_html(look=None):
    """{tag: (start html, end html)} for the look: what the projector, the Live screen and previews all draw."""
    look = look or load_look()
    align = look['align']
    shadow = 'text-shadow:0 0.04em 0.12em rgba(0,0,0,0.75);' if look['shadow'] else ''
    common = 'text-align:{a};text-align-last:{l};line-height:{h}%;color:{c};{s}'.format(
        a=align, l='left' if align == 'justify' else align, h=look['line'], c=look['color'], s=shadow)
    english = 'font-family:{f};font-weight:{w};{caps}'.format(
        f=_stack(look['en_font'], ENGLISH_FALLBACK), w=look['en_weight'],
        caps='text-transform:uppercase;' if look['caps'] else '')
    khmer = 'font-family:{f};font-weight:{w};font-size:{s}%;line-height:{h}%;'.format(
        f=_stack(look['km_font'], KHMER_FALLBACK), w=look['km_weight'], s=look['km_scale'],
        h=max(look['line'], 150))
    number = ('font-size:0.55em;vertical-align:0.6em;line-height:0;font-weight:700;margin-right:0.18em;'
              'color:{c};font-family:{f};'.format(c=look['number_color'], f=_stack(look['en_font'],
                                                                                   ENGLISH_FALLBACK)))
    if not look['numbers']:
        number = 'display:none;'
    return {
        'alb': ('<div class="al-bible al-stack" style="width:100%;{}">'.format(common), '</div>'),
        'albs': ('<div class="al-bible al-side" style="width:100%;display:flex;gap:5%;align-items:flex-start;'
                 '{}">'.format(common), '</div>'),
        'alen': ('<div class="al-en" lang="en" style="flex:1 1 0;min-width:0;{}">'.format(english), '</div>'),
        'alkm': ('<div class="al-km" lang="km" style="flex:1 1 0;min-width:0;{}">'.format(khmer), '</div>'),
        'aln': ('<sup class="al-n" style="{}">'.format(number), '</sup>'),
        'alref': ('<div class="al-ref" style="font-family:{f};font-size:{s}em;font-weight:600;opacity:0.85;'
                  'color:{c};margin-{m}:0.7em;letter-spacing:0.02em;flex-basis:100%;">'.format(
                      f=_stack(look['en_font'], ENGLISH_FALLBACK), s=look['ref_scale'] / 100, c=look['ref_color'],
                      m='bottom' if look['ref_place'] == 'above' else 'top'), '</div>'),
        'alhl': ('<span class="al-hl" style="color:{};">'.format(look['highlight_color']), '</span>'),
        'albd': ('<strong style="font-weight:800;">', '</strong>'),
        'alit': ('<em>', '</em>'),
        'alul': ('<span style="text-decoration:underline;">', '</span>'),
    }


def install_tags(look=None):
    """(Re)register our formatting tags with OpenLP: hidden, never saved with the user's own tags."""
    from openlp.core.lib.formattingtags import FormattingTags
    keep = [tag for tag in FormattingTags.html_expands if not OUR_TAG.match(tag.get('start tag', '').strip('{}'))]
    FormattingTags.html_expands[:] = keep
    tags = []
    every = dict(tag_html(look))
    for look_called, saved in {**_visiting, **saved_looks()}.items():
        every.update({name + suffix_of(look_called): pair for name, pair in tag_html(saved).items()})
    # longest first: "{albs}" must be replaced before anything that could be a prefix of it
    for name, (start, end) in sorted(every.items(), key=lambda kv: -len(kv[0])):
        tags.append({'desc': 'Abundant Life Bible ({})'.format(name), 'start tag': '{%s}' % name,
                     'start html': start, 'end tag': '{/%s}' % name, 'end html': end,
                     'protected': True, 'temporary': True,
                     # "hidden" makes OpenLP leave the words out of the plain text (stage view, remote, search):
                     # right for verse numbers and the reference, not for the passage itself
                     'hidden': name.split('x')[0] in ('aln', 'alref')})
    FormattingTags.add_html_tags(tags)


# ----- version names -------------------------------------------------------------------------------------------

def _overrides():
    return {str(k): str(v) for k, v in _stored(ABBR_KEY).items()}


def save_abbreviations(given):
    clean = {}
    for name, abbr in (given or {}).items():
        abbr = re.sub(r'[^\w\-]', '', str(abbr or ''))[:10]
        if abbr:
            clean[str(name)[:200]] = abbr
    _settings().setValue(ABBR_KEY, json.dumps(clean))
    return clean


def guess_abbreviation(name, label=''):
    """'English Standard Version, Public Domain' -> 'ESV'; 'Khmer Standard Version' -> 'KSV'."""
    for text in (label, name):
        text = str(text or '').strip()
        if not text:
            continue
        found = re.search(r'\(([A-Z0-9\-]{2,8})\)', text)
        if found:
            return found.group(1)
        main = re.split(r'[,(;:]| - | – ', text)[0].strip()
        known = KNOWN_ABBR.get(main.lower())
        if known:
            return known
        for key, abbr in KNOWN_ABBR.items():
            if main.lower().startswith(key):
                return abbr
        if re.fullmatch(r'[A-Z0-9\-]{2,8}', main):
            return main
    main = re.split(r'[,(;:]| - | – ', str(label or name))[0].strip()
    found = re.findall(r"[^\W_][\w']*", main)
    words = [w for w in found if w.lower() not in SMALL_WORDS] or found
    if not words:
        return str(name)[:6]
    if len(words) == 1:
        return words[0][:6].upper() if len(words[0]) > 6 else words[0]
    return ''.join(w if w.isdigit() else w[0] for w in words).upper()[:8]


def abbreviation(name, label=''):
    return _overrides().get(name) or guess_abbreviation(name, label)


def is_khmer(text):
    text = str(text or '')
    return len(KHMER.findall(text)) > max(3, len(text) // 10)


# ----- slides --------------------------------------------------------------------------------------------------

def _escape(text):
    return str(text or '').replace('<', '&lt;').replace('>', '&gt;').replace('{', '(').replace('}', ')')


_MARK = re.compile(r'\[\[(\d{1,3}(?::\d{1,3})?)\]\]')
FORMATS = {'b': 'albd', 'i': 'alit', 'u': 'alul', 'hl': 'alhl'}
_FORMAT = re.compile(r'\[(/?)(b|i|u|hl)\]')


def _balanced(text):
    """The words with every [b], [i], [u] and [hl] closed, in the right order (bad ones are left out)."""
    out, open_tags = [], []
    at = 0
    for match in _FORMAT.finditer(text):
        out.append(text[at:match.start()])
        at = match.end()
        closing, name = match.group(1), match.group(2)
        if not closing:
            if name not in open_tags:
                open_tags.append(name)
                out.append(f'[{name}]')
        elif name in open_tags:
            while open_tags:  # close what was opened after it first, then open those again
                last = open_tags.pop()
                out.append(f'[/{last}]')
                if last == name:
                    break
    out.append(text[at:])
    out.extend(f'[/{name}]' for name in reversed(open_tags))
    return ''.join(out)


def _tidy(text):
    """One space between words; the operator's own line breaks are kept (no more than one empty line)."""
    lines = [re.sub(r'\s+', ' ', line).strip() for line in str(text or '').replace('\r', '').split('\n')]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()


def block_text(block, look, suffix=''):
    """One language's text, with [[12]] verse-number marks and [b] [i] [u] [hl] turned into our tags."""
    lang = 'km' if block.get('lang') == 'km' else 'en'

    def number(n):
        if lang == 'km' and look['km_digits']:
            n = n.translate(KHMER_DIGITS)
        return '{aln%s}%s{/aln%s}' % (suffix, n, suffix)

    def line_text(line):
        parts = _MARK.split(line)
        out = [number(part) if index % 2 else _escape(part) for index, part in enumerate(parts)]
        return re.sub(r'\s*(\{aln(?:x[0-9a-f]{6})?\})', r' \1', ''.join(out)).strip()
    body = '{br}'.join(line_text(line) for line in _balanced(_tidy(block.get('text'))).split('\n'))
    body = _FORMAT.sub(lambda m: '{%s%s%s}' % (m.group(1), FORMATS[m.group(2)], suffix), body)
    return '{al%s%s}%s {/al%s%s}' % (lang, suffix, body, lang, suffix)


def slide_text(slide, layout, reference=None, look=None, suffix=''):
    """The raw text of one slide (what the service file keeps): {alb}{alen}…{/alen}{alkm}…{/alkm}{/alb}."""
    look = look or load_look()
    wrapper = ('albs' if layout == 'side' else 'alb') + suffix
    blocks = [b for b in slide.get('blocks') or [] if str(b.get('text') or '').strip()]
    body = ''.join(block_text(b, look, suffix) for b in blocks)
    if reference:
        ref = '{alref%s}%s{/alref%s}' % (suffix, _escape(reference), suffix)
        body = ref + body if look['ref_place'] == 'above' and layout != 'side' else body + ref
    return '{%s}%s{/%s}' % (wrapper, body, wrapper)


def verses_to_slides(groups, order='en', verse_lines=False):
    """[[ {lang, verses:[(n, text)]}, … ] per slide] -> [{blocks:[{lang, text}]}] with [[n]] marks."""
    slides = []
    for group in groups:
        blocks = []
        for part in group:
            text = ('\n' if verse_lines else ' ').join(
                '[[{}]] {}'.format(n, re.sub(r'\s+', ' ', str(t)).strip()) for n, t in part['verses'])
            blocks.append({'lang': part['lang'], 'text': text})
        blocks.sort(key=lambda b: 0 if b['lang'] == order else 1)
        slides.append({'blocks': blocks})
    return slides


def clean_slides(given):
    """Slides sent from the Live screen: [{blocks:[{lang, text}]}], limited and tidied."""
    slides = []
    for slide in (given or [])[:200]:
        blocks = []
        for block in (slide or {}).get('blocks', [])[:4]:
            text = str((block or {}).get('text') or '')[:6000].strip()
            if text:
                blocks.append({'lang': 'km' if block.get('lang') == 'km' else 'en', 'text': text})
        if blocks:
            slides.append({'blocks': blocks})
    return slides


# ----- the theme -----------------------------------------------------------------------------------------------

def make_theme(look=None, name=THEME_NAME):
    """Save the "Abundant Life Bible" theme (or a saved look's own) from the default theme with the look's size,
    colour and background."""
    look = look or load_look()
    manager = _registry().get('theme_manager')
    if manager is None:
        return None
    base = manager.get_theme_data(manager.global_theme)
    theme = copy.deepcopy(base)
    theme.theme_name = name
    theme.font_main_name = look['en_font']
    theme.font_main_size = int(look['size'])
    theme.font_main_color = look['color']
    theme.font_main_bold = False
    theme.font_main_italics = False
    theme.font_main_line_adjustment = int(look['line']) - 100
    theme.font_main_letter_adjustment = 0
    theme.font_main_outline = False
    theme.font_main_shadow = False  # our own softer shadow is in the text's style
    theme.font_footer_name = look['en_font']
    theme.display_horizontal_align = {'left': 0, 'right': 1, 'center': 2, 'justify': 3}[look['align']]
    theme.display_vertical_align = {'top': 0, 'middle': 1, 'bottom': 2}[look['valign']]
    picture = Path(look['bg_image']) if look['background'] == 'image' and look['bg_image'] else None
    if picture is not None and picture.is_file():
        theme.background_type = 'image'
        theme.background_source = picture
        theme.background_filename = manager.theme_path / name / picture.name
    elif look['background'] == 'color':
        theme.background_type = 'solid'
        theme.background_color = look['bg_color']
        theme.background_filename = None
        theme.background_source = None
    elif getattr(base, 'background_filename', None) and base.background_type != 'stream':
        source = Path(str(base.background_filename))
        theme.background_source = source
        theme.background_filename = manager.theme_path / name / source.name
        if base.background_type == 'video':  # can be large: play the default theme's own file, don't copy it
            theme.background_filename = source
    if getattr(theme, 'allive_area', ''):  # a part of the screen chosen for songs is too small for a passage
        theme.allive_area = ''
        theme.font_main_override = False
        theme.set_default_header()
    try:
        manager.old_background_image_path = None
        manager.save_theme(theme)
        manager._theme_list[name] = manager._get_theme_data(name)
    except Exception:
        log.exception('Sunday Prep: saving the Bible theme')
        return None
    return theme


# ----- fonts and fitting on OpenLP's screens -------------------------------------------------------------------

def fonts_css(data_uris=False):
    """@font-face rules for the bundled fonts: file addresses for the Live pages, data for OpenLP's screens."""
    rules = []
    for family, faces in BUNDLED.items():
        for weight, name in faces:
            path = FILES / 'fonts' / name
            if not path.exists():
                continue
            if data_uris:
                src = 'data:font/woff2;base64,' + base64.b64encode(path.read_bytes()).decode('ascii')
            else:
                src = 'fonts/' + name
            rules.append("@font-face{font-family:'%s';font-style:normal;font-weight:%d;font-display:block;"
                         "src:url(%s) format('woff2');}" % (family, weight, src))
    return '\n'.join(rules)


_injection = {'script': None}


def screen_script():
    """JavaScript that gives a screen our fonts and shrinks a Bible slide that is too big for it."""
    if _injection['script'] is None:
        fit = (FILES / 'bible-fit.js').read_text(encoding='utf-8')
        css = fonts_css(data_uris=True)
        _injection['script'] = ('(function(){if(window.__alFonts)return;window.__alFonts=1;'
                                'var s=document.createElement("style");s.id="al-bible-fonts";s.textContent=%s;'
                                '(document.head||document.documentElement).appendChild(s);})();\n%s'
                                % (json.dumps(css), fit))
    return _injection['script']


def _inject(window):
    try:
        window.webview.page().runJavaScript(screen_script())
    except RuntimeError:
        pass  # closed
    except Exception:
        log.debug('Sunday Prep: Bible fonts not given to a screen', exc_info=True)


def _connect(window):
    if getattr(window, '_al_bible_fonts', False):
        return
    try:
        window.webview.loadFinished.connect(lambda ok, w=window: ok and _inject(w))
        window._al_bible_fonts = True
    except Exception:
        log.debug('Sunday Prep: could not watch a screen for Bible fonts', exc_info=True)
        return
    if getattr(window, '_is_initialised', False):
        _inject(window)


_patched = {'done': False}


def watch_screens():
    """Give every OpenLP screen (projector, previews, the one OpenLP measures slides on) our fonts, now and later."""
    try:
        from openlp.core.display.window import DisplayWindow
    except Exception:
        return
    if not _patched['done']:
        original = DisplayWindow.__init__

        def __init__(self, *args, **kwargs):
            original(self, *args, **kwargs)
            _connect(self)
        __init__._sunday_prep = True
        DisplayWindow.__init__ = __init__
        _patched['done'] = True
    registry = _registry()
    windows = []
    for name in ('live_controller', 'preview_controller'):
        controller = registry.get(name)
        if controller is not None:
            windows.extend(getattr(controller, 'displays', []) or [])
            if getattr(controller, 'preview_display', None) is not None:
                windows.append(controller.preview_display)
    renderer = registry.get('renderer')
    if renderer is not None:
        windows.append(renderer)
    for window in windows:
        if hasattr(window, 'webview'):
            _connect(window)


# ----- applying a new look -------------------------------------------------------------------------------------

def our_items():
    manager = _registry().get('service_manager')
    found = []
    for entry in getattr(manager, 'service_items', []) or []:
        item = entry['service_item']
        if is_ours(item):
            found.append(item)
    return found


def is_ours(item):
    try:
        return isinstance(item.data_string, dict) and DATA_KEY in item.data_string
    except Exception:
        return False


def refresh_items(items=None):
    """Draw these Bible items (all of ours if None) again, on the projector too if one is showing."""
    registry = _registry()
    items = our_items() if items is None else items
    for item in items:
        try:
            item._clear_slides_cache()
        except Exception:
            pass
    if not items:
        return
    manager = registry.get('service_manager')
    try:
        manager.repaint_service_list(-1, -1)
    except Exception:
        log.debug('Sunday Prep: service list not repainted', exc_info=True)
    for name in ('live_controller', 'preview_controller'):
        controller = registry.get(name)
        current = getattr(controller, 'service_item', None)
        if current is None:
            continue
        # the controllers show a copy of the service's item: hand them the changed one again
        same = next((item for item in items if item is current or
                     str(item.unique_identifier) == str(current.unique_identifier)), None)
        if same is None and is_ours(current):
            same = current
            try:
                fill_item(current)
            except Exception:
                pass
        if same is not None:
            try:
                controller.refresh_service_item(same)
            except Exception:
                log.exception('Sunday Prep: re-drawing the Bible passage on %s', name)


def apply_look(look):
    look = save_look(look)
    install_tags(look)
    make_theme(look)
    for item in our_items():
        fill_item(item)  # where the reference goes and Khmer numbers are in the slides themselves
    refresh_items()
    return look


def initialise():
    """At start-up: our tags, theme and fonts, before any saved service with Bible passages is opened."""
    look = load_look()
    install_tags(look)
    watch_screens()
    watch_services()
    if not _patched.get('global'):
        try:
            # the Bible theme takes its background from the default theme: follow it when that changes
            _registry().register_function('theme_change_global', lambda *args: start_theme())
            _patched['global'] = True
        except Exception:
            log.debug('Sunday Prep: not following the default theme', exc_info=True)
    return look


def watch_services():
    """A service from another computer can hold a passage with a look saved there: know it before it is drawn."""
    from openlp.core.lib.serviceitem import ServiceItem
    if _patched.get('services') or not hasattr(ServiceItem, 'set_from_service'):
        return
    original = ServiceItem.set_from_service

    def set_from_service(self, service_item, *args, **kwargs):
        try:
            data = service_item['serviceitem']['header'].get('data')
            passage = data.get(DATA_KEY) if isinstance(data, dict) else None
            if passage and passage.get('look_name'):
                welcome_look(passage['look_name'], passage.get('look'))
        except Exception:
            log.debug('Sunday Prep: the look of a passage was not read', exc_info=True)
        return original(self, service_item, *args, **kwargs)
    ServiceItem.set_from_service = set_from_service
    _patched['services'] = True


def welcome_look(name, look):
    if name in saved_looks() or name in _visiting or not look:
        return
    _visiting[name] = clean_look(look)
    install_tags()
    make_theme(_visiting[name], theme_of(name))


def start_theme():
    """Once OpenLP's themes are loaded."""
    try:
        make_theme()
        for name, look in {**_visiting, **saved_looks()}.items():
            make_theme(look, theme_of(name))
    except Exception:
        log.exception('Sunday Prep: making the Bible theme')


# ----- the service item ----------------------------------------------------------------------------------------

def build_item(slides, *, title, footer, layout, reference_mode, reference, meta, look=None, look_called=None):
    """A Bible service item of ours from [{blocks}] slides."""
    from openlp.core.lib.serviceitem import ItemCapabilities, ServiceItem
    look = look or load_look()
    plugin = _registry().get('plugin_manager').get_plugin_by_name('bibles')
    item = ServiceItem(plugin)
    item.add_icon()
    item.title = title
    item.theme = THEME_NAME
    for capability in (ItemCapabilities.CanPreview, ItemCapabilities.CanLoop, ItemCapabilities.CanEditTitle,
                       ItemCapabilities.ProvidesOwnTheme):
        item.add_capability(capability)
    item.raw_footer = list(footer) if reference_mode == 'footer' else []
    data = dict(meta)
    data.update({'layout': layout, 'reference_mode': reference_mode, 'reference': reference, 'slides': slides,
                 'footer': list(footer)})  # kept, so the footer can be switched off and on again
    item.data_string = {DATA_KEY: data}
    if look_called:
        use_look(item, look_called)
    else:
        fill_item(item, look)
    item.from_plugin = False
    return item


def fill_item(item, look=None):
    """Make the slides again from the passage's words. The item keeps its id (OpenLP gives it a new one with every
    slide that is added, and then nobody could tell it is still the same item)."""
    data = item.data_string[DATA_KEY]
    own = named_look(data.get('look_name'))
    suffix = suffix_of(data['look_name']) if own else ''
    look = own or look or load_look()
    ref = data.get('reference') if data.get('reference_mode') == 'slide' else None
    was = item.unique_identifier
    item.slides = []
    for slide in data.get('slides') or []:
        item.add_from_text(slide_text(slide, data.get('layout'), ref, look, suffix))
    if was:
        item.unique_identifier = was
    try:
        item._clear_slides_cache()
    except Exception:
        pass


def plain_reference(title):
    return html.unescape(str(title or ''))
