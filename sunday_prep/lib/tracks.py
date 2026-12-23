"""
Worship tracks: a song's click and guide cues for the band's in-ears, played by the Live screen (live/tracks.js).

Each song's audio files are kept in OpenLP's data folder, in sunday_prep/tracks/<song id>, with a small tracks.json:
their names, volumes, and when each slide changes ("steps", learned at rehearsal). Plain Python, no OpenLP imports,
so it is easy to test.
"""
import json
import shutil
import threading
import uuid
from pathlib import Path

PARTS = ('click', 'cues')
AUDIO = ('.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg')
VOLUME = 80
LONGEST = 60 * 60 * 1000
_lock = threading.RLock()


class Tracks:
    def __init__(self, folder):
        self.folder = Path(folder)

    def _song(self, song_id):
        return self.folder / str(int(song_id))

    def _load(self, song_id):
        try:
            data = json.loads((self._song(song_id) / 'tracks.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def _write(self, song_id, data):
        folder = self._song(song_id)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / 'tracks.tmp'
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        tmp.replace(folder / 'tracks.json')

    def info(self, song_id):
        """{'title', 'parts': {'click': {'file', 'name'}}, 'volumes': {'click': 80...}, 'steps', 'order'}"""
        data = self._load(song_id)
        folder = self._song(song_id)
        parts = {part: value for part, value in (data.get('parts') or {}).items()
                 if part in PARTS and (folder / value['file']).is_file()}
        volumes = {part: (data.get('volumes') or {}).get(part, VOLUME) for part in PARTS}
        return {'title': data.get('title', ''), 'parts': parts, 'volumes': volumes,
                'steps': data.get('steps') or [], 'order': data.get('order', '')}

    def has(self, song_id):
        return bool(self.info(song_id)['parts'])

    def path(self, song_id, part):
        value = self.info(song_id)['parts'].get(part)
        return self._song(song_id) / value['file'] if value else None

    def add(self, song_id, title, part, name, save):
        """Keep one audio file for a song. save(path) writes it (a web upload's own save)."""
        if part not in PARTS:
            raise ValueError('choose click or cues')
        name = Path(str(name).replace('\\', '/')).name
        suffix = Path(name).suffix.lower()
        if suffix not in AUDIO:
            raise ValueError('that isn\'t a sound file ALLive can play (use WAV, MP3, M4A, FLAC or OGG)')
        folder = self._song(song_id)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f'{part}-{uuid.uuid4().hex[:8]}{suffix}'  # a new name each time: never an old copy
        try:
            save(str(target))
            with _lock:
                data = self._load(song_id)
                parts = data.setdefault('parts', {})
                old = parts.get(part)
                parts[part] = {'file': target.name, 'name': name[:200]}
                data['title'] = str(title)
                if old and (part == 'click' or 'click' not in parts):  # another click: the slide times no longer fit
                    data.pop('steps', None)
                    data.pop('order', None)
                self._write(song_id, data)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        if old:
            self._discard(folder / old['file'])
        return self.info(song_id)

    def remove(self, song_id, part):
        with _lock:
            data = self._load(song_id)
            old = (data.get('parts') or {}).pop(part, None)
            if old:
                self._write(song_id, data)
        if old:
            self._discard(self._song(song_id) / old['file'])
        if not self.has(song_id):
            shutil.rmtree(str(self._song(song_id)), ignore_errors=True)
        return self.info(song_id)

    def change(self, song_id, volumes=None, steps=None, order=None):
        """Volumes (0-100), and the slide times: [{'slide': 0, 'at': ms}] for the slides in this order."""
        if not self.has(song_id):
            raise ValueError('this song has no click or cues')
        with _lock:
            data = self._load(song_id)
            if volumes:
                kept = data.setdefault('volumes', {})
                for part in PARTS:
                    if part in volumes:
                        kept[part] = max(0, min(100, int(volumes[part])))
            if steps is not None:
                clean = [{'slide': int(s['slide']), 'at': int(s['at'])} for s in steps[:500]]
                clean = [s for s in clean if s['slide'] >= 0 and 0 <= s['at'] <= LONGEST]
                if len(clean) < 2:
                    raise ValueError('nothing to keep: move through at least two slides while the track plays')
                data['steps'] = sorted(clean, key=lambda s: s['at'])
                data['order'] = str(order or '')[:4000]
            self._write(song_id, data)
        return self.info(song_id)

    @staticmethod
    def _discard(path):
        try:
            path.unlink()
        except OSError:  # Windows: still being sent to a player; it stays behind, unused
            pass
