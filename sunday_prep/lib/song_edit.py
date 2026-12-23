"""
Songs and custom slides, edited from the Live screen: the words, sections, order, writers, folders, theme and
comments; words changed for one service only; what a song was before each change; and deleting and restoring.

Everything here runs on OpenLP's main thread (live_api.on_main).
"""
import copy
import json
import logging
import re
from datetime import datetime

log = logging.getLogger(__name__)

# v1, c2, and also the names imported songs can have: v1a, v2.1. Never spaces: the order is split on them
TAG = re.compile(r'^[vcbpieo](\d[\w.\-]{0,11}|[a-z]{1,2})$')
FORCED_BREAK = '[--}{--]'  # OpenLP always starts a new slide here ("[---]" only when the words don't fit)
WORDS_KEY = 'sunday_prep_words'
KEEP_VERSIONS = 10
KEEP_DELETED = 30


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _songs():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active() or plugin.media_item is None:
        raise ValueError('the Songs plugin is switched off')
    return plugin


def _song(song_id):
    from openlp.plugins.songs.lib.db import Song
    song = _songs().manager.get_object(Song, int(song_id))
    if song is None:
        raise ValueError('that song isn\'t in the library')
    return song


# ----- reading and checking -------------------------------------------------------------------------------------------

def song_content(song):
    """Everything of a song that can be edited here."""
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    sections = [{'tag': re.sub(r'\s+', '', f'{a.get("type", "v").lower()[:1]}{a.get("label", "1").lower()}'),
                 'text': str(text)} for a, text in SongXML().get_verses(song.lyrics)]
    return {'title': str(song.title), 'alternate': str(song.alternate_title or ''),
            'authors': [str(a.display_name) for a in song.authors],
            'ccli': str(song.ccli_number or ''), 'copyright': str(song.copyright or ''),
            'order': ' '.join(t.lower() for t in (song.verse_order or '').split()), 'sections': sections,
            'folders': sorted(str(t.name) for t in (song.topics or [])), 'theme': str(song.theme_name or ''),
            'comments': str(song.comments or '')}


def song_for_editing(song_id, item_id=None):
    """The song from the library; with an item's id, also the words it has in this service only (own_words)."""
    from .live_api import _find
    song = _song(song_id)
    data = dict(song_content(song), id=int(song.id), versions=len(_store()['versions'].get(str(song.id), [])),
                themes=theme_names())
    item = _find(item_id)[1] if item_id else None
    if item is not None and str(item.name) == 'songs':
        words = item_words(item)
        data['item'] = str(item_id)
        if words:
            data['own_words'] = True
            data['sections'], data['order'] = words['sections'], words['order']
    return data


def theme_names():
    from . import bible_look
    names = _registry().get('theme_manager').get_theme_names()
    return sorted((n for n in names if not n.startswith(bible_look.THEME_NAME)), key=str.lower)


def check_sections(data):
    sections, tags = [], set()
    for section in data.get('sections') or []:
        tag = str(section.get('tag', '')).lower().strip()
        text = str(section.get('text', '')).replace('\r\n', '\n').strip('\n')
        if not TAG.match(tag):
            raise ValueError(f'"{tag}" isn\'t a section name (v1, c1, b1, p1, i1, e1, o1)')
        if tag in tags:
            raise ValueError(f'there are two sections called {tag.upper()}')
        if not text.strip():
            continue
        tags.add(tag)
        # OpenLP splits only at a forced break with a line of its own
        text = re.sub(r'[ \t]*\n?[ \t]*\[--\}\{--\][ \t]*\n?', '\n' + FORCED_BREAK + '\n', text).strip('\n')
        text = re.sub(r'^(?:\[--\}\{--\]\n?)+|(?:\n?\[--\}\{--\])+$', '', text)
        sections.append((tag, text))
    if not sections:
        raise ValueError('the song needs some words')
    order = [t for t in str(data.get('order', '')).lower().split() if t]
    unknown = [t for t in dict.fromkeys(order) if t not in tags]
    if unknown:
        raise ValueError('the order uses ' + ', '.join(t.upper() for t in unknown) + ', which isn\'t a section')
    return sections, order


def check_song(data):
    """The song as sent from the editor, checked. Raises ValueError with a plain reason."""
    title = ' '.join(str(data.get('title', '')).split())[:255]
    if not title:
        raise ValueError('the song needs a title')
    sections, order = check_sections(data)
    authors = [' '.join(str(a).split())[:255] for a in data.get('authors') or [] if str(a).strip()]
    return {'title': title, 'alternate': ' '.join(str(data.get('alternate', '')).split())[:255],
            'sections': sections, 'order': order, 'authors': list(dict.fromkeys(authors)),
            'ccli': re.sub(r'\D', '', str(data.get('ccli', '')))[:20],
            'copyright': ' '.join(str(data.get('copyright', '')).split())[:255]}


# ----- earlier versions and deleted songs -------------------------------------------------------------------------

def _store_path():
    from openlp.core.common.applocation import AppLocation
    return AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'song_versions.json'


def _store():
    try:
        data = json.loads(_store_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {'versions': data.get('versions') or {}, 'deleted': data.get('deleted') or []}


def _write_store(data):
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)


def _now():
    return datetime.now().isoformat(timespec='seconds')


def _keep_version(song_id, content):
    data = _store()
    versions = data['versions'].setdefault(str(song_id), [])
    if not versions or versions[0]['song'] != content:
        versions.insert(0, {'saved': _now(), 'song': content})
        del versions[KEEP_VERSIONS:]
        _write_store(data)


def versions(song_id):
    """What the song was before its last changes, newest first."""
    return [dict(v['song'], saved=v['saved']) for v in _store()['versions'].get(str(song_id), [])]


def deleted_songs():
    return [{'index': i, 'title': d['song']['title'], 'deleted': d['deleted']}
            for i, d in enumerate(_store()['deleted'])]


# ----- saving -----------------------------------------------------------------------------------------------------

def save_song(data):
    """Create or update a song and refresh it in the service. With 'only_here' (an item's id) the words change in
    this service only. A new song with a title already in the library answers {'duplicate': [titles]} first."""
    from openlp.plugins.songs.lib import clean_song
    from openlp.plugins.songs.lib.db import Author, Song, Topic
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    if data.get('only_here'):
        return save_words_here(str(data['only_here']), data)
    plugin = _songs()
    manager = plugin.manager
    song_id = data.get('id')
    checked = check_song(data)
    if song_id:
        song = _song(song_id)
        before = song_content(song)
    else:
        if not data.get('allow_duplicate'):
            from .openlp_songs import songs_with_title
            same = songs_with_title(checked['title'])
            if same:
                return {'duplicate': same}
        song, before = Song(), None
    theme = str(data.get('theme') or '')
    if theme and theme not in _registry().get('theme_manager').get_theme_names():
        raise ValueError(f'there is no theme called {theme}')
    song.title = checked['title']
    song.alternate_title = checked['alternate']
    xml = SongXML()
    for tag, text in checked['sections']:
        xml.add_verse_to_lyrics(tag[0], tag[1:], text)
    song.lyrics = str(xml.extract_xml(), 'utf-8')
    song.verse_order = ' '.join(checked['order'])
    song.ccli_number = checked['ccli']
    song.copyright = checked['copyright']
    if 'theme' in data:
        song.theme_name = theme or None
    if 'comments' in data:
        song.comments = str(data.get('comments') or '').replace('\r\n', '\n')[:4000]
    if isinstance(data.get('folders'), list):
        wanted_folders = {str(f) for f in data['folders']}
        for topic in list(song.topics):
            if str(topic.name) not in wanted_folders:
                song.topics.remove(topic)
        have = {str(t.name) for t in song.topics}
        for name in wanted_folders - have:
            topic = manager.get_object_filtered(Topic, Topic.name == name)
            if topic is not None:
                song.topics.append(topic)
    wanted = checked['authors']
    for author_song in list(song.authors_songs):
        if str(author_song.author.display_name) not in wanted:
            song.authors_songs.remove(author_song)
    have = {str(a.display_name) for a in song.authors}
    for name in wanted:
        if name in have:
            continue  # already a writer of this song
        author = manager.get_object_filtered(Author, Author.display_name == name)
        if author is None:
            parts = name.split(' ')
            author = Author(first_name=' '.join(parts[:-1]) or name, last_name=parts[-1] if len(parts) > 1 else '',
                            display_name=name)
        song.add_author(author)
    clean_song(manager, song)
    if not manager.save_object(song):
        raise ValueError('OpenLP couldn\'t save the song')
    if before is not None and before != song_content(song):
        _keep_version(song.id, before)
    refresh_song_everywhere(plugin, song.id)
    return {'id': int(song.id), 'title': str(song.title)}


def _build_song_item(plugin, song_id):
    from openlp.core.lib import ServiceItemContext
    media_item = plugin.media_item
    item = media_item.build_service_item(media_item.create_item_from_id(song_id), context=ServiceItemContext.Service)
    if item:
        item.edit_id = song_id
    return item


def refresh_song_everywhere(plugin, song_id):
    """OpenLP's song list, and the song in the open service (and on screen), show the new words. An item whose words
    were changed for this service only keeps them."""
    from . import flow
    try:
        _registry().execute('songs_load_list')
    except Exception:
        pass
    try:
        for entry in list(_registry().get('service_manager').service_items):
            old = entry['service_item']
            if str(old.name) == 'songs' and str(old.edit_id) == str(song_id) and not item_words(old):
                new = _build_song_item(plugin, song_id)
                if new:
                    flow.replace_item(old, new)
    except Exception:
        log.exception('Sunday Prep: the service could not be updated with the edited song')


def delete_song(song_id):
    """Take a song out of the library. It is kept with the deleted songs, and stays in the open service."""
    from openlp.plugins.songs.lib import delete_song as openlp_delete
    song = _song(song_id)
    if song.media_files:
        raise ValueError('this song has a backing track; delete it in OpenLP, so the track isn\'t lost by mistake')
    from .live_api import song_tracks
    if song_tracks().has(song_id):
        raise ValueError('this song has a click or cues; remove them first (put the song live, then Click & cues), so they '
                         'aren\'t lost by mistake')
    data = _store()
    data['deleted'].insert(0, {'deleted': _now(), 'song': song_content(song)})
    del data['deleted'][KEEP_DELETED:]
    data['versions'].pop(str(song_id), None)
    _write_store(data)
    title = str(song.title)
    openlp_delete(int(song_id))
    try:
        _registry().execute('songs_load_list')
    except Exception:
        pass
    return {'deleted': title}


def restore_deleted(index):
    data = _store()
    if not 0 <= int(index) < len(data['deleted']):
        raise ValueError('that song isn\'t kept any more')
    content = data['deleted'][int(index)]['song']
    content = dict(content, theme=content.get('theme') if content.get('theme') in theme_names() else '')
    saved = save_song(dict(content, allow_duplicate=True))
    data = _store()
    del data['deleted'][int(index)]
    _write_store(data)
    return saved


# ----- words for this service only --------------------------------------------------------------------------------

def item_words(item):
    """{'sections': [{tag, text}], 'order': 'v1 c1'} if this item's words were changed for this service only."""
    data = getattr(item, 'data_string', None)
    return data.get(WORDS_KEY) if isinstance(data, dict) else None


def fill_words(item, words):
    """Make a song item's slides from words given (the item keeps its id and everything else)."""
    from openlp.plugins.songs.lib import VerseType
    was = item.unique_identifier
    texts = {s['tag']: s['text'] for s in words['sections']}
    upper = bool(_registry().get('settings').value('songs/uppercase songs'))
    first = [s for s in item.slides if 'songs_first_slide_type' in (s.get('metadata') or {})]
    item.slides = first
    for tag in words['order'].split() or list(texts):
        name = VerseType.translated_tags[VerseType.from_tag(tag[0])] + tag[1:]
        for piece in texts[tag].split(FORCED_BREAK + '\n'):
            item.add_from_text('{uc}' + piece + '{/uc}' if upper else piece, name)
    item.unique_identifier = was
    try:
        item._clear_slides_cache()
    except Exception:
        pass


def save_words_here(item_id, data):
    """Change the words of a song in this service only; the song library stays as it is."""
    from . import flow
    from .live_api import _find
    _, item = _find(item_id)
    if item is None or str(item.name) != 'songs' or not isinstance(item.data_string, dict):
        raise ValueError('that song isn\'t in the service any more')
    sections, order = check_sections(data)
    words = {'sections': [{'tag': tag, 'text': text} for tag, text in sections], 'order': ' '.join(order)}
    with flow.step(f'Change the words of “{flow.shown_title(item)}”'):
        item.data_string[WORDS_KEY] = words
        fill_words(item, words)
        flow.changed(_registry().get('service_manager'), _find(item_id)[0])
    flow.show_again(item)
    return {'id': item.edit_id and int(item.edit_id), 'item': str(item_id), 'title': flow.shown_title(item)}


def use_library_words(item_id):
    """Forget the words changed for this service: the item shows the library's song again."""
    from . import flow
    from .live_api import _find
    _, item = _find(item_id)
    if item is None or not item_words(item):
        raise ValueError('that song already has the library\'s words')
    set_words(item, None)
    flow.show_again(item)
    return {'item': str(item_id)}


def set_words(item, words):
    """Used by undo as well: own words, or None for the library's."""
    from . import flow
    if words:
        item.data_string[WORDS_KEY] = copy.deepcopy(words)
        fill_words(item, words)
        return
    with flow.step(f'Use the library\'s words for “{flow.shown_title(item)}”'):
        fresh = _build_song_item(_songs(), item.edit_id)
        if not fresh:
            raise ValueError('that song isn\'t in the library any more')
        was = item.unique_identifier
        item.slides, item.data_string = fresh.slides, fresh.data_string
        item.theme = flow.own_theme(item) or fresh.theme
        item.unique_identifier = was
        try:
            item._clear_slides_cache()
        except Exception:
            pass
        flow.changed(_registry().get('service_manager'))


# ----- helping in the editor --------------------------------------------------------------------------------------

def split_text(text, keep_chords=False):
    """Pasted lyrics cut into sections (headings, blank lines and repeated choruses are understood)."""
    from .lyrics import parse_lyrics
    parsed = parse_lyrics(str(text or '')[:60000], keep_chords=bool(keep_chords))
    if not parsed.verses:
        raise ValueError('there are no words in that')
    return {'title': parsed.title, 'sections': [{'tag': t.lower(), 'text': words} for t, words in parsed.verses],
            'order': ' '.join(t.lower() for t in parsed.order), 'authors': parsed.authors,
            'ccli': parsed.ccli_number, 'copyright': parsed.copyright,
            'notes': [n for n in parsed.notes if not n.startswith('No title')]}


def preview(data):
    """The slides these words make, cut to fit the screen by OpenLP itself: [{tag, text}]."""
    from openlp.core.lib.serviceitem import ItemCapabilities, ServiceItem
    sections, order = check_sections(data)
    item = ServiceItem(_songs())
    item.add_capability(ItemCapabilities.CanSoftBreak)
    theme = str(data.get('theme') or '')
    if theme in theme_names():
        item.theme = theme
        item.add_capability(ItemCapabilities.ProvidesOwnTheme)
    fill_words(item, {'sections': [{'tag': t, 'text': x} for t, x in sections], 'order': ' '.join(order)})
    return {'slides': [{'tag': str(f.get('verse', '')), 'text': str(f.get('text', ''))}
                       for f in item.display_slides][:300]}


# ----- custom slides ----------------------------------------------------------------------------------------------

def _custom():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('custom')
    if plugin is None or not plugin.is_active():
        raise ValueError('the Custom Slides plugin is switched off (Settings > Manage Plugins)')
    return plugin


def custom_for_editing(custom_id):
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    from openlp.plugins.custom.lib.db import CustomSlide
    custom = _custom().db_manager.get_object(CustomSlide, int(custom_id))
    if custom is None:
        raise ValueError('those slides aren\'t in Custom Slides any more')
    return {'id': int(custom.id), 'title': str(custom.title), 'theme': str(custom.theme_name or ''),
            'credits': str(custom.credits or ''), 'themes': theme_names(),
            'slides': [str(verse[1]) for verse in CustomXML(custom.text).get_verses()]}


def save_custom(data):
    """New custom slides into the service (and OpenLP's Custom Slides), or a change to some already made (id)."""
    from openlp.plugins.custom.lib.customxmlhandler import CustomXML
    from openlp.plugins.custom.lib.db import CustomSlide
    from . import flow
    from .live_api import add_to_service
    plugin = _custom()
    title = ' '.join(str(data.get('title') or '').split())[:255]
    slides = [str(s).replace('\r\n', '\n').strip('\n') for s in data.get('slides') or [] if str(s).strip()][:200]
    if not slides:
        raise ValueError('type the words for the slide')
    title = title or slides[0].strip().split('\n')[0][:60]
    theme = str(data.get('theme') or '')
    if theme and theme not in theme_names():
        raise ValueError(f'there is no theme called {theme}')
    xml = CustomXML()
    for number, text in enumerate(slides, 1):
        xml.add_verse_to_lyrics('custom', str(number), text)
    if data.get('id'):
        custom = plugin.db_manager.get_object(CustomSlide, int(data['id']))
        if custom is None:
            raise ValueError('those slides aren\'t in Custom Slides any more')
    else:
        custom = CustomSlide(credits='')
    custom.title, custom.text = title, str(xml.extract_xml(), 'utf-8')
    if 'theme' in data:
        custom.theme_name = theme or None
    if 'credits' in data:
        custom.credits = ' '.join(str(data.get('credits') or '').split())[:255]
    plugin.db_manager.save_object(custom)
    result = {'id': int(custom.id), 'title': title, 'added': False}
    if data.get('id'):
        for entry in list(_registry().get('service_manager').service_items):
            old = entry['service_item']
            if str(old.name) == 'custom' and str(old.edit_id) == str(custom.id) and not flow.is_cue(old):
                new = plugin.media_item.build_service_item(plugin.media_item.create_item_from_id(custom.id))
                if new:
                    flow.replace_item(old, new)
    else:
        result['added'] = bool(add_to_service('custom', custom.id, str(data.get('where') or 'next')))
    try:
        plugin.media_item.on_search_text_button_clicked()
    except Exception:
        pass
    return result
