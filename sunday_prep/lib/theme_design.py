"""
The theme designer on the Live screen: a projector theme from scratch, with a colour, picture, video or moving
background, and "Design with Claude".

Themes stay OpenLP's own themes, so OpenLP, sync and backups treat them like any other. What OpenLP has no place for is
kept as extra text in the theme's own file (OpenLP keeps what it doesn't know):

    allive_motion   the recipe of a moving background (JSON text), so it can be changed later. The Live screen draws it
                    (live/motion.js) and saves it as an ordinary looping video, which is what the projector plays.
    allive_dim      how much a video is darkened behind the words, in percent (Chrome's projector does it)
    allive_area     where on the screen the words go, in percent of the screen (JSON text)

The checks at the top need no OpenLP, so a later ALLive without OpenLP can use the same designs.
"""
import copy
import json
import logging
import re
import shutil
import uuid
from pathlib import Path

from . import claude, control

log = logging.getLogger(__name__)

VIDEO_SUFFIXES = {'.mp4', '.m4v', '.mov', '.webm', '.mkv', '.avi', '.wmv', '.mpg', '.mpeg'}
PICTURE_SUFFIXES = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.gif'}
BACKGROUNDS = ('solid', 'gradient', 'image', 'video', 'transparent')
DIRECTIONS = ('vertical', 'horizontal', 'leftTop', 'leftBottom', 'circular')
LAYER_KINDS = ('glow', 'rays', 'bokeh', 'dust', 'waves', 'mist')
LAYER_MOVES = ('up', 'down', 'left', 'right', 'still')
MAX_ART = 40000
# drawn as a picture (never put into a page), and still nothing that runs or loads anything
ART_NOT_ALLOWED = re.compile(r'<\s*(script|foreignObject|iframe|image|use|style|animate|set|!)|\bon\w+\s*='
                             r'|href\s*=\s*["\'](?!#)|url\((?!["\']?#)', re.I)
FONT_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9 \-]{0,60}$')
POSTER = 'poster.jpg'
MAX_POSTER = 4 * 1024 * 1024
WHOLE = {'x': 0, 'y': 0, 'w': 100, 'h': 90}


# ----- checking a design (no OpenLP) --------------------------------------------------------------------------------

def _number(value, low, high, default):
    try:
        return max(low, min(high, int(round(float(value)))))
    except (TypeError, ValueError, OverflowError):
        return default


def _colour(value, default):
    return str(value).upper() if control.COLOR.match(str(value)) else default


def clean_art(svg):
    """A drawing (SVG text) that is safe to draw as a picture, or ''."""
    svg = str(svg or '').strip()
    if not svg.startswith('<svg') or not svg.endswith('</svg>') or len(svg) > MAX_ART or ART_NOT_ALLOWED.search(svg):
        return ''
    if 'xmlns=' not in svg[:400]:
        svg = svg.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    return svg


def clean_motion(motion):
    """A moving background's recipe with only known parts, all in range; None when there isn't one."""
    if isinstance(motion, str):
        try:
            motion = json.loads(motion) if motion.strip() else None
        except ValueError:
            motion = None
    if not isinstance(motion, dict):
        return None
    colours = [_colour(c, '') for c in (motion.get('colors') or [])[:3]]
    colours = [c for c in colours if c] or ['#0B1026', '#1B2A5C']
    layers = []
    for layer in (motion.get('layers') or [])[:4]:
        if isinstance(layer, dict) and layer.get('kind') in LAYER_KINDS:
            layers.append({
                'kind': layer['kind'], 'color': _colour(layer.get('color'), '#FFFFFF'),
                'opacity': _number(layer.get('opacity'), 0, 100, 40), 'size': _number(layer.get('size'), 1, 100, 50),
                'count': _number(layer.get('count'), 1, 120, 8), 'speed': _number(layer.get('speed'), 1, 4, 1),
                'move': layer.get('move') if layer.get('move') in LAYER_MOVES else 'still',
                'behind_art': bool(layer.get('behind_art'))})
    return {'colors': colours, 'angle': _number(motion.get('angle'), 0, 360, 180), 'layers': layers,
            'vignette': _number(motion.get('vignette'), 0, 100, 30),
            'seconds': _number(motion.get('seconds'), 8, 30, 16), 'art': clean_art(motion.get('art')),
            'style': str(motion.get('style') or 'custom')[:20]}


def clean_area(area):
    """Where the words go, in percent of the screen; None for the whole screen."""
    if isinstance(area, str):
        try:
            area = json.loads(area) if area.strip() else None
        except ValueError:
            area = None
    if not isinstance(area, dict):
        return None
    x, y = _number(area.get('x'), 0, 80, 0), _number(area.get('y'), 0, 80, 0)
    out = {'x': x, 'y': y, 'w': _number(area.get('w'), 20, 100 - x, 100 - x),
           'h': _number(area.get('h'), 10, 100 - y, 100 - y)}
    return None if out == WHOLE else out


def join_fonts(font, khmer):
    """OpenLP keeps one font name; the screen reads "Inter, Kantumruy Pro" as: this one, then that for Khmer."""
    names = []
    for name in (font, khmer):
        name = ' '.join(str(name or '').split())
        if name and FONT_NAME.match(name) and name not in names:
            names.append(name)
    return ', '.join(names)


def split_fonts(stored):
    names = [n.strip() for n in str(stored or '').split(',')]
    return names[0], names[1] if len(names) > 1 else ''


def clean_design(design):
    """The parts of a design OpenLP's theme needs. Raises ValueError with a plain reason."""
    design = dict(design or {})
    background = design.pop('background', None)
    if background not in BACKGROUNDS:
        raise ValueError('choose a background')
    out = {'fields': control.check_theme_fields(design), 'background': background}
    if 'font' in out['fields']:
        fonts = join_fonts(out['fields']['font'], design.get('khmer_font'))
        if fonts:
            out['fields']['font'] = fonts
    out['letter_spacing'] = _number(design.get('letter_spacing'), -10, 40, 0)
    out['fade'] = bool(design.get('fade'))
    direction = design.get('gradient_direction')
    out['gradient_direction'] = direction if direction in DIRECTIONS else 'vertical'
    out['dim'] = _number(design.get('dim'), 0, 90, 0)
    out['area'] = clean_area(design.get('area'))
    out['motion'] = clean_motion(design.get('motion')) if background == 'video' else None
    out['under_video'] = _colour(design.get('under_video'), '#000000')
    return out


def clean_name(name):
    """A theme name that is also a safe folder name on every computer."""
    name = ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]', ' ', str(name or '')).split())[:80].strip('. ')
    if not name or name in ('-1', 'None'):
        raise ValueError('give the theme a name')
    return name


# ----- OpenLP's themes (main thread) --------------------------------------------------------------------------------

def _manager():
    return control._themes()


def _ours(name):
    from .bible_look import THEME_NAME
    return name == THEME_NAME or name.startswith(THEME_NAME + ' - ')


def _file_of(theme):
    path = getattr(theme, 'background_filename', None)
    path = Path(str(path)) if path else None
    return path if path is not None and path.is_file() else None


def _screen():
    from .projector import projector_size
    return projector_size()


def _place(theme, area):
    """Put the words in their part of the screen (None: OpenLP's usual whole screen)."""
    if area is None:
        if getattr(theme, 'allive_area', ''):
            theme.font_main_override = False
            theme.set_default_header()
        theme.allive_area = ''
        return
    width, height = _screen()
    theme.allive_area = json.dumps(area, sort_keys=True)
    theme.font_main_override = True
    theme.font_main_x = round(width * area['x'] / 100)
    theme.font_main_y = round(height * area['y'] / 100)
    theme.font_main_width = round(width * area['w'] / 100)
    theme.font_main_height = round(height * area['h'] / 100)


def refit(*args):
    """Another projector size (or a theme from another computer): work out the words' places again."""
    try:
        manager = _manager()
        for name in list(manager.get_theme_names()):
            theme = manager.get_theme_data(name)
            area = clean_area(getattr(theme, 'allive_area', ''))
            if area is None:
                continue
            before = (theme.font_main_x, theme.font_main_y, theme.font_main_width, theme.font_main_height)
            _place(theme, area)
            if before != (theme.font_main_x, theme.font_main_y, theme.font_main_width, theme.font_main_height):
                _write(manager, theme)
    except Exception:
        log.exception('Sunday Prep: placing the words of themes')


def _write(manager, theme):
    manager.old_background_image_path = None  # left over from OpenLP's own editor: it would delete that file
    theme.background_source = theme.background_filename  # already in the theme's folder: nothing to copy
    manager.save_theme(theme)


def describe(name):
    """Everything the designer shows of a theme."""
    out = control.theme_for_editing(name)
    theme = _manager().get_theme_data(name)
    out['font'], out['khmer_font'] = split_fonts(out['font'])
    out['letter_spacing'] = int(getattr(theme, 'font_main_letter_adjustment', 0) or 0)
    out['fade'] = bool(theme.display_slide_transition)
    out['gradient_direction'] = theme.background_direction
    out['dim'] = _number(getattr(theme, 'allive_dim', 0), 0, 90, 0)
    out['area'] = clean_area(getattr(theme, 'allive_area', ''))
    out['motion'] = clean_motion(getattr(theme, 'allive_motion', '')) if out['background'] == 'video' else None
    path = _file_of(theme) if out['background'] in ('image', 'video') else None
    out['has_file'], out['file_name'] = path is not None, path.name if path else ''
    return out


def flags(name):
    """For the theme picker: is it a video theme, and does it have a still picture of the video yet?"""
    try:
        theme = _manager().get_theme_data(name)
        if str(theme.background_type).lower() != 'video' or _file_of(theme) is None:
            return {}
        return {'video': True, 'poster': (_manager().theme_path / name / POSTER).is_file()}
    except Exception:
        return {}


def fonts():
    """Fonts to offer: ours (on every computer), then the ones installed here."""
    from . import bible_look
    installed = set()
    try:
        try:
            from PyQt5.QtGui import QFontDatabase
            installed = {str(f) for f in QFontDatabase().families()}
        except ImportError:  # pragma: no cover
            from PySide6.QtGui import QFontDatabase
            installed = {str(f) for f in QFontDatabase.families()}
    except Exception:
        log.debug('Sunday Prep: installed fonts not listed', exc_info=True)
    names = sorted((f for f in installed if FONT_NAME.match(f)), key=str.lower)[:400]
    return {'everywhere': ['Inter'], 'khmer': list(bible_look.KHMER_FONTS), 'installed': names}


def videos():
    """The videos in OpenLP's Media library, to use behind the words."""
    from . import library
    item = library.media_item('media')
    if item is None:
        return []
    out = []
    for entry in item.manager.get_all_objects(item.item_class):
        path = Path(str(entry.file_path))
        if path.suffix.lower() in VIDEO_SUFFIXES and path.is_file():
            out.append({'id': str(entry.id), 'name': path.name, 'path': path})
    return sorted(out, key=lambda v: v['name'].lower())


def video_path(video_id):
    return next((v['path'] for v in videos() if v['id'] == str(video_id)), None)


def prepare(name, new):
    """Check the name before any file is copied. Returns (name, its folder)."""
    manager = _manager()
    names = manager.get_theme_names()
    if new:
        name = clean_name(name)
        # folders on a Mac or Windows don't tell "Grace" from "grace"
        if name.lower() in {n.lower() for n in names} or (Path(str(manager.theme_path)) / name).exists():
            raise ValueError('there is already a theme called ' + name)
    elif name not in names:
        raise ValueError('there is no theme called ' + str(name))
    if _ours(name):
        raise ValueError('that name belongs to the Bible looks: change those in the Bible window')
    return name, Path(str(manager.theme_path)) / name


def save(name, design, base=None, new=False, media=None, poster=None):
    """
    Save a theme. ``base``: the theme it starts from (None: from scratch). ``media``: a new picture or video, already
    in the theme's folder; without one, the one it has is kept.
    """
    from openlp.core.lib.theme import Theme
    from .live_api import list_themes, set_theme
    manager = _manager()
    clean = clean_design(design)
    if new and base is not None and base not in manager.get_theme_names():
        raise ValueError('there is no theme called ' + str(base))
    source = name if not new else base
    theme = copy.deepcopy(manager.get_theme_data(source)) if source else Theme()
    before = _file_of(theme)
    folder = Path(str(manager.theme_path)) / name
    kind = clean['background']
    if kind in ('image', 'video'):
        suffixes = PICTURE_SUFFIXES if kind == 'image' else VIDEO_SUFFIXES
        if media is None:
            if before is None or before.suffix.lower() not in suffixes:
                raise ValueError('choose a picture' if kind == 'image' else 'choose a video')
            media = before
            if new:
                folder.mkdir(parents=True, exist_ok=True)
                media = folder / before.name
                shutil.copyfile(str(before), str(media))
                if poster is None and (before.parent / POSTER).is_file():
                    shutil.copyfile(str(before.parent / POSTER), str(folder / POSTER))
        theme.background_filename = Path(media)
    else:
        theme.background_filename = theme.background_source = None
    theme.theme_name = name
    theme.background_type = kind
    theme.background_direction = clean['gradient_direction']
    theme.background_border_color = clean['under_video']  # OpenLP's previews show this instead of a video
    for field, value in clean['fields'].items():
        setattr(theme, control.THEME_FIELDS[field][0], value)
    theme.font_main_letter_adjustment = clean['letter_spacing']
    if clean['fade'] != bool(theme.display_slide_transition):
        theme.display_slide_transition = clean['fade']
        theme.display_slide_transition_type = 0  # fade
    theme.font_footer_name = theme.font_main_name
    theme.allive_dim = clean['dim'] if kind == 'video' else 0
    theme.allive_motion = json.dumps(clean['motion'], ensure_ascii=False) if clean['motion'] else ''
    _place(theme, clean['area'])
    if poster is not None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / POSTER).write_bytes(poster)
    _write(manager, theme)
    manager.load_themes()
    manager.update_preview_images([name])
    data = list_themes()
    if data.get('current') == name:
        data = set_theme(name)  # the projector shows the change straight away
    if data.get('global') == name:
        from . import bible_look
        bible_look.start_theme()  # Bible passages take this theme's background
    if not new and before is not None and before != theme.background_filename and before.parent == folder:
        try:
            before.unlink()
        except OSError:
            log.info('Sunday Prep: the old background is still in use and stays: %s', before.name)
    return {'saved': name, 'themes': data}


def set_poster(name, poster):
    """A still picture of a theme's video (made by the Live screen), for its small picture."""
    manager = _manager()
    if name not in manager.get_theme_names() or not flags(name):
        raise ValueError('there is no video theme called ' + str(name))
    (Path(str(manager.theme_path)) / name / POSTER).write_bytes(poster)
    manager.update_preview_images([name])
    return {'saved': name}


def delete(name):
    from openlp.core.state import State
    from .live_api import list_themes
    manager = _manager()
    if name not in manager.get_theme_names() or _ours(name):
        raise ValueError('there is no theme called ' + str(name))
    data = list_themes()
    if name in (data['global'], data['current']):
        raise ValueError('this theme is in use: choose another one first')
    used = sum(int(plugin.uses_theme(name) or 0) for plugin in State().list_plugins())
    if used:
        raise ValueError(f'{used} song{"s" if used != 1 else ""} or slides use this theme: change those first')
    from . import flow
    from openlp.core.common.registry import Registry
    for entry in Registry().get('service_manager').service_items:
        if flow.own_theme(entry['service_item']) == name:
            raise ValueError('“' + entry['service_item'].title + '” in the service uses this theme')
    manager.delete_theme(name)
    manager.load_themes()
    return {'deleted': name, 'themes': list_themes()}


def install():
    """Small pictures of video themes show the video's still picture behind the words (OpenLP shows a plain colour)."""
    try:
        from openlp.core.ui.themeprogressform import ThemeProgressForm
    except ImportError:
        return
    original = ThemeProgressForm.get_preview
    if getattr(original, '_sunday_prep', False):
        return

    def get_preview(form, theme_name, theme_data):
        try:
            if str(theme_data.background_type).lower() == 'video':
                poster = Path(str(_manager().theme_path)) / theme_name / POSTER
                if poster.is_file():
                    theme_data = copy.deepcopy(theme_data)
                    theme_data.background_type = 'image'
                    theme_data.background_filename = poster
        except Exception:
            log.debug('Sunday Prep: still picture not used', exc_info=True)
        return original(form, theme_name, theme_data)
    get_preview._sunday_prep = True
    ThemeProgressForm.get_preview = get_preview


# ----- Design with Claude -------------------------------------------------------------------------------------------

DESIGN_SYSTEM = """You design projector themes for the songs of Abundant Life, a Khmer and English church. A theme \
is a background with the song's words on top, seen by a room from a distance, in the dark or in daylight, by people \
of every age. Words are the point: they must be easy to read on every frame, so keep the background calm and clearly \
darker or lighter than the words where the words are, with no bright or busy detail behind them.

Sizes are in points on a {width} x {height} screen; 44 to 72 suits songs of two to four lines. A shadow of 2 to 6 \
helps on moving backgrounds; use an outline only when the background needs it. White or a very light tint is usually \
the best word colour. Khmer script is taller than Latin and has marks above and below, so give line_spacing 10 to 30 \
and don't use tight spacing or letter_spacing other than 0 unless the words are only English. Use fonts only from \
the lists given; Inter and the Khmer fonts are on every church computer, other fonts may be missing on some.

area is where the words go, in percent of the screen (x, y, w, h). The songwriter and copyright line sits in the \
bottom tenth, so keep y + h at 90 or less. The usual is x 4, y 4, w 92, h 84.

{background}

name is short and plain (two to four words). why is one short sentence in plain words for a volunteer: no jargon, no \
numbers. If the request asks for something you can't make here (filmed video, photos, logos or pictures of people), \
make the closest calm design you can and say so in why."""

MOTION_HELP = """You make the background yourself as a moving background (background "motion") that loops without a \
join, or a still "solid" or "gradient" if that suits the request better. A moving background is drawn from: colors \
(2 or 3, a gradient along angle, 180 is top to bottom), vignette (darker edges, 0 to 100), seconds (one loop, 12 to \
24; longer is calmer), and up to 4 layers:
- glow: large soft clouds of light. count 2 to 6, size 40 to 100, opacity 20 to 60
- rays: beams of light from the top. count 4 to 12, size is how wide, opacity 10 to 35
- bokeh: soft round lights drifting. count 10 to 40, size 5 to 40, opacity 10 to 40
- dust: tiny sparkles or stars. count 30 to 120, size 5 to 30, opacity 30 to 90
- waves: slow flowing ribbons across the lower part. count 2 to 6, size is their height, opacity 10 to 40
- mist: wide drifting haze. count 3 to 8, size 40 to 100, opacity 10 to 40
speed is 1 (calm, the usual) to 4. move is the way bokeh, dust and mist drift.
art is an optional still drawing on top of the gradient, for a scene such as hills, a horizon, a simple cross or \
leaves: one SVG with viewBox="0 0 1920 1080" and only simple shapes, paths, groups and gradients in defs (no text, \
images, styles, scripts, filters or links), transparent where the background should show, under 6000 characters. Keep \
it quiet and away from the words. Leave art as "" when it isn't needed. A layer with behind_art true is drawn behind \
the art, for example light behind hills."""

OWN_HELP = """The background is the church's own {kind}, shown in the attached still. You can't change it: set \
background to "{kind}", and choose the words' look, their area, and dim (0 to 90: how much the background is \
darkened) so the words read clearly on it. Fill in motion with empty layers and art "": it isn't used."""


def _object(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def design_schema(own=None):
    text, number, yes = {'type': 'string'}, {'type': 'integer'}, {'type': 'boolean'}
    layer = _object({'kind': {'type': 'string', 'enum': list(LAYER_KINDS)}, 'color': text, 'opacity': number,
                     'size': number, 'count': number, 'speed': number,
                     'move': {'type': 'string', 'enum': list(LAYER_MOVES)}, 'behind_art': yes})
    motion = _object({'colors': {'type': 'array', 'items': text}, 'angle': number, 'vignette': number,
                      'seconds': number, 'layers': {'type': 'array', 'items': layer}, 'art': text})
    design = _object({
        'name': text, 'why': text, 'font': text, 'khmer_font': text, 'size': number, 'color': text, 'bold': yes,
        'italics': yes, 'line_spacing': number, 'letter_spacing': number,
        'align': {'type': 'string', 'enum': ['left', 'center', 'right']},
        'valign': {'type': 'string', 'enum': ['top', 'middle', 'bottom']},
        'outline': yes, 'outline_color': text, 'outline_size': number,
        'shadow': yes, 'shadow_color': text, 'shadow_size': number, 'footer_size': number, 'footer_color': text,
        'area': _object({'x': number, 'y': number, 'w': number, 'h': number}), 'fade': yes, 'dim': number,
        'background': {'type': 'string', 'enum': [own] if own else ['motion', 'solid', 'gradient']},
        'background_color': text, 'gradient_start': text, 'gradient_end': text,
        'gradient_direction': {'type': 'string', 'enum': list(DIRECTIONS)}, 'motion': motion})
    return _object({'designs': {'type': 'array', 'items': design}})


def tidy_answer(design, font_list, own=None):
    """One of Claude's designs, as the designer on the page uses it: every value checked, never trusted."""
    out = {'name': ' '.join(str(design.get('name') or 'New theme').split())[:60],
           'why': ' '.join(str(design.get('why') or '').split())[:300]}
    known = set(font_list['everywhere']) | set(font_list['installed'])
    out['font'] = design.get('font') if design.get('font') in known else 'Inter'
    out['khmer_font'] = design.get('khmer_font') if design.get('khmer_font') in font_list['khmer'] else \
        font_list['khmer'][0]
    colours = {'color': '#FFFFFF', 'outline_color': '#000000', 'shadow_color': '#000000', 'footer_color': '#FFFFFF',
               'background_color': '#101820', 'gradient_start': '#101820', 'gradient_end': '#000000'}
    for field, default in colours.items():
        out[field] = _colour(design.get(field), default)
    numbers = {'size': (20, 140, 56), 'line_spacing': (-20, 80, 10), 'letter_spacing': (-5, 20, 0),
               'outline_size': (0, 10, 2), 'shadow_size': (0, 20, 4), 'footer_size': (8, 40, 14), 'dim': (0, 90, 0)}
    for field, (low, high, default) in numbers.items():
        out[field] = _number(design.get(field), low, high, default)
    for field in ('bold', 'italics', 'outline', 'shadow', 'fade'):
        out[field] = bool(design.get(field))
    out['align'] = {'left': 0, 'right': 1}.get(design.get('align'), 2)
    out['valign'] = {'top': 0, 'bottom': 2}.get(design.get('valign'), 1)
    out['area'] = clean_area(design.get('area'))
    if out['area'] and out['area']['y'] + out['area']['h'] > 92:  # the copyright line needs the bottom
        out['area']['h'] = max(10, 90 - out['area']['y'])
    out['gradient_direction'] = design.get('gradient_direction') if design.get('gradient_direction') in DIRECTIONS \
        else 'vertical'
    background = design.get('background')
    out['background'] = own or (background if background in ('motion', 'solid', 'gradient') else 'motion')
    out['motion'] = clean_motion(design.get('motion')) if out['background'] == 'motion' else None
    if out['background'] == 'motion':
        out['motion'] = dict(out['motion'] or clean_motion({}), style='custom')
        out['dim'] = min(out['dim'], 60)
    return out


def ask_claude(key, request, current=None, own=None, still=None, font_list=None, screen=(1920, 1080)):
    """
    Three designs for a described look, or (with ``current``) one changed version of that design.
    ``own``: 'image' or 'video' when the background is the church's own file, with ``still`` a picture of it.
    """
    request = str(request or '').strip()[:1500]
    if not request:
        raise claude.ClaudeError('Describe the look you want first.')
    if own not in (None, 'image', 'video'):
        own = None
    background = OWN_HELP.format(kind=own) if own else MOTION_HELP
    system = DESIGN_SYSTEM.format(width=screen[0], height=screen[1], background=background)
    text = (f'Fonts for English: {", ".join((font_list["everywhere"] + font_list["installed"])[:150])}\n'
            f'Fonts for Khmer: {", ".join(font_list["khmer"])}\n\n')
    if current:
        known = design_schema()['properties']['designs']['items']['properties']
        shown = {k: v for k, v in current.items() if k in known}
        shown = json.dumps(shown, ensure_ascii=False)[:60000]
        text += (f'<current_design>\n{shown}\n</current_design>\n\nChange this '
                 'design as asked and keep everything else the same. (align: 0 left, 1 right, 2 centre; valign: 0 top, '
                 f'1 middle, 2 bottom.) Give exactly one design.\n\nThe change: {request}')
    else:
        text += f'Give exactly three designs that are clearly different from each other.\n\nThe look: {request}'
    content = [{'type': 'text', 'text': text}]
    if own and still:
        media_type, data = claude.decode_image(still)
        content.insert(0, {'type': 'image', 'source': {'type': 'base64', 'media_type': media_type, 'data': data}})
    answer = claude.call(key, system, content, effort='medium', schema=design_schema(own), max_tokens=32000)
    designs = [tidy_answer(d, font_list, own) for d in (answer.get('designs') or []) if isinstance(d, dict)]
    if not designs:
        raise claude.ClaudeError('Claude didn\'t come up with a design. Try describing it differently.')
    return designs[:1] if current else designs[:3]


# ----- web endpoints ------------------------------------------------------------------------------------------------

def add_routes(views, active):
    from flask import abort, jsonify, request, send_file
    from openlp.core.api.lib import login_required
    from . import live_api, sync
    on_main = live_api.on_main
    install()
    try:
        from openlp.core.common.registry import Registry
        Registry().register_function('config_screen_changed', refit)
    except Exception:
        log.debug('Sunday Prep: not following the projector size', exc_info=True)

    def answer(work):
        active()
        try:
            return jsonify(work())
        except (ValueError, claude.ClaudeError) as error:
            return jsonify({'error': str(error)}), 400
        except Exception as error:
            log.exception('Sunday Prep theme designer')
            return jsonify({'error': f'Something went wrong: {error}'}), 500

    def picture_sent(name):
        upload = request.files.get(name)
        if upload is None:
            return None
        data = upload.read(MAX_POSTER + 1)
        if len(data) > MAX_POSTER or not data.startswith(b'\xff\xd8'):
            raise ValueError('the still picture isn\'t a JPEG')
        return data

    @views.route('/theme-design')
    def theme_design_start():
        """What the designer needs to begin: fonts, videos, screen size, and the theme when changing one."""
        name = request.args.get('name')  # read here: OpenLP's main thread knows nothing of the web request

        def work():
            out = {'fonts': fonts(), 'screen': list(_screen()),
                   'videos': [{'id': v['id'], 'name': v['name']} for v in videos()]}
            if name:
                out['theme'] = describe(name)
            return out
        return answer(lambda: on_main(work))

    @views.route('/theme-design', methods=['POST'])
    @login_required
    def theme_design_save():
        def work():
            if (request.content_length or 0) > live_api.UPLOAD_LIMIT:
                raise ValueError('that video is too big (over 500 MB)')
            try:
                design = json.loads(request.form.get('design') or '{}')
            except ValueError:
                raise ValueError('the design didn\'t arrive properly: try again')
            clean = clean_design(design)  # any problem is said before files are copied
            new = request.form.get('new') == '1'
            base = request.form.get('base') or None
            poster = picture_sent('poster')
            wanted = request.form.get('name') or ''
            name, folder = on_main(lambda: prepare(wanted, new))
            media, there = None, folder.exists()
            if clean['background'] in ('image', 'video'):
                suffixes = PICTURE_SUFFIXES if clean['background'] == 'image' else VIDEO_SUFFIXES
                upload, video_id = request.files.get('media'), request.form.get('video_id')
                source = None
                if upload is None and video_id:
                    source = on_main(lambda: video_path(video_id))
                    if source is None:
                        raise ValueError('that video isn\'t in the library any more')
                if upload is not None or source is not None:
                    suffix = Path(upload.filename or '' if upload is not None else source.name).suffix.lower()
                    if suffix not in suffixes:
                        raise ValueError('that kind of file can\'t be used as a background')
                    # a new file name each time, so no screen keeps showing the old one
                    media = folder / f'background-{uuid.uuid4().hex[:8]}{suffix}'
                    folder.mkdir(parents=True, exist_ok=True)
            try:
                if media is not None:  # copied here, not on OpenLP's main thread: a long video takes a while
                    if upload is not None:
                        upload.save(str(media))
                    else:
                        shutil.copyfile(str(source), str(media))
                saved = on_main(lambda: save(name, design, base=base, new=new, media=media, poster=poster))
            except Exception:
                if new and not there:
                    shutil.rmtree(str(folder), ignore_errors=True)
                elif media is not None and media.exists():
                    media.unlink()
                raise
            sync.nudge()
            return saved
        return answer(work)

    @views.route('/theme-poster', methods=['POST'])
    @login_required
    def theme_poster():
        def work():
            poster = picture_sent('poster')
            if poster is None:
                raise ValueError('no picture')
            name = request.form.get('name') or ''
            return on_main(lambda: set_poster(name, poster))
        return answer(work)

    @views.route('/theme-delete', methods=['POST'])
    @login_required
    def theme_delete():
        name = str((request.get_json(silent=True) or {}).get('name', ''))
        return answer(lambda: on_main(lambda: delete(name)))

    @views.route('/theme-media')
    def theme_media():
        """A theme's own picture or video, or a library video, for the designer's preview."""
        active()
        name, video_id = request.args.get('name'), request.args.get('video')

        def find():
            if video_id:
                return video_path(video_id)
            manager = _manager()
            return _file_of(manager.get_theme_data(name)) if name in manager.get_theme_names() else None
        path = on_main(find)
        if path is None:
            abort(404)
        return send_file(str(path), conditional=True, max_age=0)

    @views.route('/claude/theme', methods=['POST'])
    @login_required
    def claude_theme():
        def work():
            data = request.get_json(silent=True) or {}
            current = data.get('current') if isinstance(data.get('current'), dict) else None
            font_list, screen = on_main(lambda: (fonts(), _screen()))
            return {'designs': ask_claude(live_api._state['claude_key']() or '', data.get('request'), current,
                                          data.get('own'), data.get('still'), font_list, screen)}
        return answer(work)
