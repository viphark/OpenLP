"""
Band view: the service's songs with their chords, for musicians' phones, tablets and laptops (and a copy to take
home). Chords are kept in the song itself as OpenLP inline chords ("[G]Way maker"), which OpenLP hides on the
projector, so one song serves the screen and the band.

Everything here runs on OpenLP's main thread (live_api.on_main).
"""
import logging
import re

log = logging.getLogger(__name__)

URL = re.compile(r'https?://[^\s<>"\']+')
TAG_NAMES = {'v': 'Verse', 'c': 'Chorus', 'b': 'Bridge', 'p': 'Pre-Chorus', 'i': 'Intro', 'e': 'Ending', 'o': 'Other'}


def _registry():
    from openlp.core.common.registry import Registry
    return Registry()


def _songs_manager():
    plugin = _registry().get('plugin_manager').get_plugin_by_name('songs')
    if plugin is None or not plugin.is_active():
        return None
    return plugin.manager


def tag_name(tag):
    """'v1' -> 'Verse 1', 'c1' -> 'Chorus', 'c2' -> 'Chorus 2'"""
    tag = str(tag or '').lower()
    letter, number = tag[:1], tag[1:]
    name = TAG_NAMES.get(letter, 'Verse')
    if number and (letter == 'v' or number != '1'):
        name += ' ' + number
    return name


def song_chart(song):
    """One song for the band: title, key, sections with chords, the order to play them, and a practice link."""
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    from .live_api import song_key
    verses = []
    try:
        for attrib, text in SongXML().get_verses(song.lyrics):
            tag = f'{attrib.get("type", "v").lower()}{attrib.get("label", "1")}'
            verses.append({'tag': tag, 'name': tag_name(tag), 'lines': str(text).replace('[---]', '').splitlines()})
    except Exception:
        log.exception('Sunday Prep band: could not read "%s"', song.title)
    tags = [v['tag'] for v in verses]
    order = [t.lower() for t in (song.verse_order or '').split() if t.lower() in tags] or tags
    authors = []
    for author_song in getattr(song, 'authors_songs', None) or []:
        author = getattr(author_song, 'author', None)
        if author is not None and author.display_name and str(author.display_name) not in authors:
            authors.append(str(author.display_name))
    practice = URL.search(str(song.comments or ''))
    return {'id': int(song.id), 'title': str(song.title), 'key': song_key(song.lyrics), 'authors': authors,
            'ccli': str(song.ccli_number or ''), 'copyright': str(song.copyright or ''),
            'has_chords': '[' in ''.join(''.join(v['lines']) for v in verses),
            'practice': practice.group(0).rstrip('.,);') if practice else '', 'sections': verses, 'order': order}


def service_set():
    """The open service for the band: songs with their charts, other items as headings ('Announcements')."""
    from openlp.plugins.songs.lib.db import Song
    from .live_api import describe_service
    manager = _songs_manager()
    service = _registry().get('service_manager').service_items
    described = {d['id']: d for d in describe_service()}
    items = []
    for entry in service:
        service_item = entry['service_item']
        item_id = str(service_item.unique_identifier)
        info = described.get(item_id, {})
        song = None
        if str(service_item.name) == 'songs' and manager is not None:
            try:
                song = manager.get_object(Song, int(service_item.edit_id))
            except Exception:
                song = None
        if song is not None:
            items.append(dict(song_chart(song), item=item_id, kind='song'))
        else:
            items.append({'item': item_id, 'kind': info.get('kind', 'other'), 'title': info.get('title', '')})
    return items


def now():
    """{'item': live item id, 'tag': the verse on screen ('c1')}"""
    live = _registry().get('live_controller')
    item = live.service_item
    if item is None:
        return {'item': None, 'tag': None}
    tag = None
    try:
        frame = item.get_frames()[live.selected_row]
        tag = str(frame.get('verse') or '').lower() or None
    except Exception:
        tag = None
    return {'item': str(item.unique_identifier), 'tag': tag}


def save_chart(song_id, text):
    """Replace a song's words with a chord chart (title and writers stay). Returns the song for the band."""
    from openlp.plugins.songs.lib import clean_song
    from openlp.plugins.songs.lib.db import Song
    from openlp.plugins.songs.lib.openlyricsxml import SongXML
    from .lyrics import parse_lyrics
    manager = _songs_manager()
    if manager is None:
        raise ValueError('the Songs plugin is switched off')
    song = manager.get_object(Song, int(song_id))
    if song is None:
        raise ValueError('that song isn\'t in the library')
    parsed = parse_lyrics(text, title=str(song.title), keep_chords=True)
    if not parsed.verses:
        raise ValueError('no words found in the chart')
    xml = SongXML()
    for tag, verse in parsed.verses:
        xml.add_verse_to_lyrics(tag[0], tag[1:], verse)
    song.lyrics = str(xml.extract_xml(), 'utf-8')
    song.verse_order = ' '.join(parsed.order)
    if parsed.ccli_number and not song.ccli_number:
        song.ccli_number = parsed.ccli_number
    if parsed.copyright and not song.copyright:
        song.copyright = parsed.copyright
    clean_song(manager, song)
    manager.save_object(song)
    try:
        _registry().execute('songs_load_list')
    except Exception:
        pass
    return dict(song_chart(song), notes=list(parsed.notes))


def set_practice_link(song_id, url):
    """Keep a practice recording link (YouTube, Spotify...) in the song's comments."""
    from openlp.plugins.songs.lib.db import Song
    manager = _songs_manager()
    song = manager.get_object(Song, int(song_id)) if manager else None
    if song is None:
        raise ValueError('that song isn\'t in the library')
    url = str(url or '').strip()
    if url and not URL.fullmatch(url):
        raise ValueError('that doesn\'t look like a web link')
    lines = [line for line in str(song.comments or '').splitlines() if not line.startswith('Practice: ')]
    if url:
        lines.append('Practice: ' + url)
    song.comments = '\n'.join(lines)
    manager.save_object(song)
    return song_chart(song)
