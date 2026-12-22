"""
Full control from the Live screen, so nobody needs OpenLP's own window on a Sunday: service files (save, open, new),
on-screen messages, themes and the projector screen. (Songs and custom slides: song_edit. The service flow: flow.)

Everything here runs on OpenLP's main thread (live_api.on_main). Nothing here opens an OpenLP dialog: a web request
must never leave a window waiting for a click on the Mac.
"""
import logging
import re
from pathlib import Path

from . import flow

log = logging.getLogger(__name__)

MAX_RECENT = 30


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


# ----- service files ------------------------------------------------------------------------------------------------

def _service_folder():
    manager = _registry().get('service_manager')
    current = manager.file_name()
    if current:
        return Path(str(current)).parent
    last = _registry().get('settings').value('servicemanager/last directory')
    return Path(str(last)) if last else None


def recent_services():
    """Services that can be opened: OpenLP's recent list and the other services in the same folder, newest first."""
    settings = _registry().get('settings')
    seen, found = set(), []

    def add(path):
        try:
            path = Path(str(path))
            if path.suffix.lower() in ('.osz', '.oszl') and path.is_file() and str(path) not in seen:
                seen.add(str(path))
                found.append(path)
        except (OSError, ValueError):
            pass
    for path in settings.value('core/recent files') or []:
        add(path)
    from . import sync
    for folder in {_service_folder(), sync.services_folder()}:  # the one the computers share, too
        if folder and folder.is_dir():
            try:
                for path in folder.iterdir():
                    if not path.name.startswith('.'):
                        add(path)
            except OSError:
                pass
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[:MAX_RECENT]


def service_state():
    manager = _registry().get('service_manager')
    current = manager.file_name()
    return {'file': Path(str(current)).name if current else '', 'modified': bool(manager.is_modified()),
            'folder': str(_service_folder() or ''),
            'recent': [{'name': p.name, 'id': flow.file_id(p), 'current': bool(current) and str(p) == str(current),
                        'changed': int(p.stat().st_mtime)} for p in recent_services()]}


def save_service(name=None, replace=False):
    """Save the open service (to its own file, or as ``name`` in the service folder). Returns the file name, None if
    it couldn't be saved, or 'exists' if another service has that name (unless ``replace``)."""
    from . import sync
    manager = _registry().get('service_manager')
    current = manager.file_name()
    recovery_copy = current and Path(str(current)).parent.name == 'recovery'
    if name or not current or recovery_copy:
        folder = sync.services_folder() or _service_folder()  # where the other computers get it, too
        clean = ' '.join(re.sub(r'[\\/:*?"<>|]', ' ', str(name or 'Service')).split())[:120] or 'Service'
        if not clean.lower().endswith('.osz'):
            clean += '.osz'
        if folder is None or folder.name == 'recovery':
            from openlp.core.common.applocation import AppLocation
            folder = AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'services'
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / clean
        if target.exists() and not replace and not (current and str(target) == str(current)):
            return 'exists'
        manager.set_file_name(target)
    if not manager.save_file():
        if name and current:
            manager.set_file_name(current)  # the service is still the one it was
        return None
    sync.nudge()
    return Path(str(manager.file_name())).name


def new_service(discard=False):
    manager = _registry().get('service_manager')
    if manager.is_modified() and not discard:
        return 'unsaved'
    manager.new_file()
    flow.forget()
    return 'new'


def open_service_file(wanted, discard=False):
    """Open one of recent_services() by its id (flow.file_id; never a path typed into a web page)."""
    manager = _registry().get('service_manager')
    if manager.is_modified() and not discard:
        return 'unsaved'
    path = flow.service_file(wanted)
    if path is None:
        return 'missing'
    if manager.load_file(path) is False:
        return 'missing'
    flow.forget()
    return 'opened'


# ----- on-screen messages --------------------------------------------------------------------------------------------

def show_message(text):
    """A message across the bottom of the projector (OpenLP's Alerts) without leaving the slide."""
    text = ' '.join(str(text or '').split())[:200]
    if not text:
        raise ValueError('type the message')
    plugin = _registry().get('plugin_manager').get_plugin_by_name('alerts')
    if plugin is None or not plugin.is_active():
        raise ValueError('the Alerts plugin is switched off (Settings > Manage Plugins)')
    _registry().get('alerts_manager').alerts_text.emit([text])  # as OpenLP's own web remote does
    return {'shown': text}


# ----- themes -------------------------------------------------------------------------------------------------------

# what the Live screen's theme editor can change: field -> (Theme attribute, kind)
THEME_FIELDS = {
    'font': ('font_main_name', 'text'), 'size': ('font_main_size', 'int'), 'color': ('font_main_color', 'color'),
    'bold': ('font_main_bold', 'bool'), 'italics': ('font_main_italics', 'bool'),
    'line_spacing': ('font_main_line_adjustment', 'int'),
    'outline': ('font_main_outline', 'bool'), 'outline_color': ('font_main_outline_color', 'color'),
    'outline_size': ('font_main_outline_size', 'int'),
    'shadow': ('font_main_shadow', 'bool'), 'shadow_color': ('font_main_shadow_color', 'color'),
    'shadow_size': ('font_main_shadow_size', 'int'),
    'align': ('display_horizontal_align', 'int'), 'valign': ('display_vertical_align', 'int'),
    'background': ('background_type', 'choice'), 'background_color': ('background_color', 'color'),
    'gradient_start': ('background_start_color', 'color'), 'gradient_end': ('background_end_color', 'color'),
    'footer_size': ('font_footer_size', 'int'), 'footer_color': ('font_footer_color', 'color'),
}
LIMITS = {'size': (8, 200), 'line_spacing': (-50, 100), 'outline_size': (0, 20), 'shadow_size': (0, 30),
          'align': (0, 3), 'valign': (0, 2), 'footer_size': (6, 80)}
BACKGROUNDS = ('solid', 'gradient', 'image', 'transparent')
COLOR = re.compile(r'^#[0-9A-Fa-f]{6}$')


def _themes():
    return _registry().get('theme_manager')


def theme_for_editing(name):
    manager = _themes()
    if name not in manager.get_theme_names():
        raise ValueError('there is no theme called ' + str(name))
    theme = manager.get_theme_data(name)
    out = {'name': name}
    for field, (attr, _) in THEME_FIELDS.items():
        value = getattr(theme, attr, None)
        out[field] = value.lower() if isinstance(value, str) and field == 'background' else value
    out['has_image'] = bool(getattr(theme, 'background_filename', None))
    return out


def check_theme_fields(fields):
    """Only known fields, of the right kind and in range. Raises ValueError with a plain reason."""
    clean = {}
    for field, value in (fields or {}).items():
        if field not in THEME_FIELDS:
            continue
        _, kind = THEME_FIELDS[field]
        if kind == 'int':
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f'{field.replace("_", " ")} must be a number')
            low, high = LIMITS.get(field, (-1000, 1000))
            value = max(low, min(high, value))
        elif kind == 'bool':
            value = bool(value)
        elif kind == 'color':
            if not COLOR.match(str(value)):
                raise ValueError(f'{field.replace("_", " ")} must be a colour like #FFFFFF')
            value = str(value).upper()
        elif kind == 'choice':
            if value not in BACKGROUNDS:
                raise ValueError('background must be one of ' + ', '.join(BACKGROUNDS))
        else:
            value = ' '.join(str(value).split())[:80]
            if not value:
                raise ValueError('choose a font')
        clean[field] = value
    return clean


def save_theme_edit(name, fields, new_name=None):
    """Change a theme (or a copy of it called ``new_name``), redraw its preview, and the projector if it's in use."""
    from .live_api import list_themes, set_theme
    manager = _themes()
    if name not in manager.get_theme_names():
        raise ValueError('there is no theme called ' + str(name))
    clean = check_theme_fields(fields)
    target = name
    if new_name:
        new_name = ' '.join(re.sub(r'[\\/:*?"<>|]', ' ', str(new_name)).split())[:80]
        if not new_name or new_name in ('-1', 'None'):
            raise ValueError('choose a name for the new theme')
        if new_name in manager.get_theme_names():
            raise ValueError('there is already a theme called ' + new_name)
        import copy
        manager.clone_theme_data(copy.deepcopy(manager.get_theme_data(name)), new_name)
        target = new_name
    theme = manager.get_theme_data(target)
    if clean.get('background') == 'image' and not getattr(theme, 'background_filename', None):
        raise ValueError('this theme has no picture yet: choose the picture in OpenLP once, then it can be edited here')
    for field, value in clean.items():
        setattr(theme, THEME_FIELDS[field][0], value)
    manager.save_theme(theme)
    manager.update_preview_images([target])
    manager.load_themes()
    data = list_themes()
    if data.get('current') == target:
        data = set_theme(target)  # the projector shows the change straight away
    return {'saved': target, 'themes': data}


# ----- which screen is the projector ---------------------------------------------------------------------------------

def screens():
    from openlp.core.display.screens import ScreenList
    out = []
    for screen in ScreenList():
        geometry = screen.geometry
        name = f'Screen {screen.number + 1}' + (' (main)' if screen.is_primary else '')
        out.append({'number': screen.number, 'name': name,
                    'size': f'{geometry.width()} × {geometry.height()}', 'projector': bool(screen.is_display)})
    return out


def set_projector_screen(number):
    """Show the projector on another screen, as in OpenLP's Settings > Screens."""
    from openlp.core.display.screens import ConfigScreenChangedEmitter, ScreenList
    screen_list = ScreenList()
    if not any(s.number == number for s in screen_list):
        raise ValueError('there is no screen ' + str(number + 1))
    screen_list.set_display_screen(number, can_save=True)
    ConfigScreenChangedEmitter().emit()  # OpenLP moves its projector window
    return f'The projector now shows on screen {number + 1}.'
