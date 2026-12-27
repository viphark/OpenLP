"""
Turning networked projectors on and off with PJLink, the language nearly every projector with a network socket speaks
(Epson, Panasonic, Sony, NEC, Barco...). Nothing here needs OpenLP.

A PJLink projector listens on port 4352. It greets with "PJLINK 0" (no password) or "PJLINK 1 <random>" (the first
command then starts with the MD5 of that random text and the password), and answers short lines such as "%1POWR ?".
"""
import hashlib
import ipaddress
import json
import logging
import socket
import threading
import time
import uuid
from pathlib import Path

log = logging.getLogger(__name__)

PORT = 4352
TIMEOUT = 4.0        # seconds to wait for a projector
STALE_SECONDS = 10   # how old an answer may be before the projector is asked again
MAX_PROJECTORS = 12
POWER = {'0': 'off', '1': 'on', '2': 'cooling', '3': 'warming'}
ERRORS = {'ERR1': 'The projector doesn\'t know that command.', 'ERR2': 'The projector didn\'t accept that.',
          'ERR3': 'The projector can\'t do that right now. If it is warming up or cooling down, wait a minute.',
          'ERR4': 'The projector reports a fault. Look at the lights on it.'}
FAULTS = ('fan', 'lamp', 'temperature', 'cover', 'filter', 'something else')


class PJLinkError(ValueError):
    """What went wrong, in words for the operator."""


def local_address(host):
    """The address of a projector on this network. Anything out on the internet is refused."""
    host = str(host or '').strip()
    if not host or len(host) > 100 or any(c in host for c in '/ :@'):
        raise PJLinkError('Type the projector\'s network address, like 192.168.1.50. '
                          'It is in the projector\'s own menu, under Network.')
    try:
        found = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise PJLinkError(f'Nothing called {host} was found on the network.') from None
    address = found[0][4][0]
    if not ipaddress.ip_address(address).is_private:
        raise PJLinkError(f'{host} isn\'t on the church\'s own network.')
    return address


def _line(stream):
    """One answer. They end with a carriage return, not a new line."""
    data = b''
    while len(data) < 256:
        byte = stream.recv(1)
        if not byte:
            break
        if byte == b'\r':
            break
        if byte != b'\n':
            data += byte
    if not data:
        raise PJLinkError('The projector closed the connection. Something else may be controlling it; try again.')
    return data.decode('utf-8', 'replace').strip()


def talk(host, commands, password='', port=PORT, timeout=TIMEOUT):
    """Send commands ('POWR ?', 'POWR 1') in one connection -> {'POWR': '1'}. A refused command raises PJLinkError."""
    address = local_address(host)
    answers = {}
    try:
        with socket.create_connection((address, int(port or PORT)), timeout) as stream:
            stream.settimeout(timeout)
            greeting = _line(stream).split()
            if not greeting or greeting[0].upper() != 'PJLINK' or len(greeting) < 2:
                raise PJLinkError('Something answered at that address, but it isn\'t a PJLink projector.')
            login = ''
            if greeting[1] == '1':
                if not password:
                    raise PJLinkError('This projector wants its PJLink password.')
                if len(greeting) < 3:
                    raise PJLinkError('The projector\'s greeting made no sense. Try again.')
                # MD5 is what PJLink uses; there is no other choice
                login = hashlib.md5((greeting[2] + password).encode('utf-8')).hexdigest()
            for command in commands:
                stream.sendall(f'{login}%1{command}\r'.encode('ascii'))
                login = ''
                name = command.split()[0]
                reply = _line(stream)
                if reply.upper().endswith('ERRA'):
                    raise PJLinkError('The projector didn\'t accept that password.')
                head, _, value = reply.partition('=')
                if head.upper() != '%1' + name:
                    raise PJLinkError('The projector gave an answer that made no sense. Try again.')
                answers[name] = value.strip()
    except socket.timeout:
        raise PJLinkError('The projector didn\'t answer in time.') from None
    except OSError:
        raise PJLinkError('The projector didn\'t answer. Check it has mains power and its network cable, and that '
                          '"standby network" is on in its menu.') from None
    return answers


def read_status(host, password='', port=PORT, timeout=TIMEOUT):
    """{'power': 'on'|'off'|'warming'|'cooling'|'unknown', 'faults': [...], 'lamp_hours': n or None}"""
    answers = talk(host, ('POWR ?', 'ERST ?', 'LAMP ?'), password, port, timeout)
    power = answers['POWR']
    if power in ('ERR4', 'ERR1', 'ERR2'):
        raise PJLinkError(ERRORS[power])
    faults = []
    if len(answers['ERST']) == len(FAULTS) and answers['ERST'].isdigit():
        faults = [name for name, state in zip(FAULTS, answers['ERST']) if state != '0']
    lamp = answers['LAMP'].split()
    return {'power': POWER.get(power, 'unknown'), 'faults': faults,
            'lamp_hours': int(lamp[0]) if lamp and lamp[0].isdigit() else None}


def switch(host, on, password='', port=PORT, timeout=TIMEOUT):
    answer = talk(host, (f'POWR {1 if on else 0}',), password, port, timeout)['POWR']
    if answer.upper() != 'OK':
        raise PJLinkError(ERRORS.get(answer.upper(), 'The projector didn\'t accept that.'))


class Projectors:
    """The projectors set up in ALLive (a small file) plus any set up in OpenLP, and what each last said."""

    def __init__(self, path, others=None):
        self.path = Path(path)
        self.others = others or (lambda: [])  # projectors OpenLP knows: [{'id', 'name', 'host', 'port', 'password'}]
        self._lock = threading.Lock()
        self._busy = {}   # {id: lock}: many projectors take one connection at a time
        self._seen = {}   # {id: {'power', 'faults', 'lamp_hours', 'error', 'at'}}
        self._asking = set()

    # ----- the list -----

    def _own(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return [p for p in data if isinstance(p, dict) and p.get('id') and p.get('host')]
        except (OSError, ValueError, TypeError):
            return []

    def _save(self, projectors):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix('.tmp')
        part.write_text(json.dumps(projectors, ensure_ascii=False, indent=1), encoding='utf-8')
        try:
            part.chmod(0o600)  # it can hold a password
        except OSError:
            pass
        part.replace(self.path)

    def _all(self):
        own = self._own()
        known = {(p['host'], int(p.get('port') or PORT)) for p in own}
        return own + [p for p in self.others() if (p['host'], int(p.get('port') or PORT)) not in known]

    def _find(self, projector_id):
        found = next((p for p in self._all() if p['id'] == projector_id), None)
        if found is None:
            raise PJLinkError('That projector is no longer in the list.')
        return found

    def add(self, name, host, password='', port=None):
        """Ask the projector first, so a wrong address or password is found now and not on Sunday."""
        host, password = str(host or '').strip(), str(password or '')
        try:
            port = int(port or PORT)
        except (TypeError, ValueError):
            port = 0
        if not 0 < port < 65536:
            raise PJLinkError('The port must be a number (nearly always 4352).')
        if len(password) > 64:
            raise PJLinkError('That password is too long for PJLink.')
        seen = read_status(host, password, port)
        with self._lock:
            projectors = self._own()
            old = next((p for p in projectors if p['host'] == host and int(p.get('port') or PORT) == port), None)
            if old is None and len(projectors) >= MAX_PROJECTORS:
                raise PJLinkError('That is as many projectors as the list holds.')
            entry = {'id': old['id'] if old else uuid.uuid4().hex[:12],
                     'name': ' '.join(str(name or '').split())[:40] or 'Projector',
                     'host': host, 'port': port, 'password': password}
            self._save([p for p in projectors if p is not old] + [entry])
        self._note(entry['id'], seen)
        return self.describe()

    def remove(self, projector_id):
        with self._lock:
            projectors = self._own()
            left = [p for p in projectors if p['id'] != projector_id]
            if len(left) == len(projectors):
                raise PJLinkError('That projector was set up in OpenLP; take it out there.')
            self._save(left)
        self._seen.pop(projector_id, None)
        return self.describe()

    # ----- on, off, and what they say -----

    def _note(self, projector_id, seen):
        self._seen[projector_id] = dict({'power': 'unknown', 'faults': [], 'lamp_hours': None, 'error': None},
                                        at=time.time(), **seen)

    def _ask(self, projector):
        with self._busy.setdefault(projector['id'], threading.Lock()):
            try:
                self._note(projector['id'], read_status(projector['host'], projector.get('password') or '',
                                                        projector.get('port')))
            except PJLinkError as error:
                self._note(projector['id'], {'error': str(error)})
            except Exception:
                log.exception('Sunday Prep: projector status')
                self._note(projector['id'], {'error': 'The projector couldn\'t be asked.'})

    def _ask_later(self, projector):
        """Ask in the background: a projector that is unplugged must never hold up the Live screen."""
        with self._lock:
            if projector['id'] in self._asking:
                return
            self._asking.add(projector['id'])

        def work():
            try:
                self._ask(projector)
            finally:
                with self._lock:
                    self._asking.discard(projector['id'])
        threading.Thread(target=work, name='projector-status', daemon=True).start()

    def describe(self, refresh=False):
        """The list for the Live screen, never with a password. Asks again (in the background) when answers are old."""
        shown = []
        for projector in self._all():
            seen = self._seen.get(projector['id'])
            if refresh and (seen is None or time.time() - seen['at'] > STALE_SECONDS):
                self._ask_later(projector)
            seen = seen or {'power': 'asking', 'faults': [], 'lamp_hours': None, 'error': None}
            shown.append({'id': projector['id'], 'name': projector['name'], 'host': projector['host'],
                          'from_openlp': bool(projector.get('from_openlp')), 'power': seen['power'],
                          'faults': seen['faults'], 'lamp_hours': seen['lamp_hours'], 'error': seen['error']})
        return {'projectors': shown}

    def switch(self, projector_id, on):
        projector = self._find(projector_id)
        with self._busy.setdefault(projector_id, threading.Lock()):
            switch(projector['host'], on, projector.get('password') or '', projector.get('port'))
        # projectors often still say the old state for a second or two
        self._note(projector_id, {'power': 'warming' if on else 'cooling'})
        self._seen[projector_id]['at'] = time.time() - STALE_SECONDS + 3
        return self.describe()


def openlp_projectors():
    """Projectors set up in OpenLP's own Projector Manager (main thread)."""
    try:
        from openlp.core.common.registry import Registry
        database = Registry().get('projector_manager').projectordb
        return [{'id': f'openlp-{p.id}', 'name': p.name or 'Projector', 'host': str(p.ip or '').strip(),
                 'port': int(p.port) if str(p.port or '').isdigit() else PORT, 'password': p.pin or '',
                 'from_openlp': True} for p in database.get_projector_all() or [] if p.ip]
    except Exception:
        log.debug('Sunday Prep: OpenLP has no projector list', exc_info=True)
        return []


_projectors = None


def add_routes(views, answer, login_required, on_main):
    def projectors():
        global _projectors
        if _projectors is None:
            from openlp.core.common.applocation import AppLocation
            _projectors = Projectors(AppLocation.get_directory(AppLocation.DataDir) / 'sunday_prep' / 'projectors.json',
                                     lambda: on_main(openlp_projectors))
        return _projectors

    @views.route('/projector-power')
    def projector_power():
        return answer(lambda data: projectors().describe(refresh=True))

    @views.route('/projector-power', methods=['POST'])
    @login_required
    def projector_power_switch():
        return answer(lambda data: projectors().switch(str(data.get('id', '')), data.get('on') is True))

    @views.route('/projector-power/add', methods=['POST'])
    @login_required
    def projector_power_add():
        return answer(lambda data: projectors().add(data.get('name'), data.get('host'), data.get('password'),
                                                    data.get('port')))

    @views.route('/projector-power/remove', methods=['POST'])
    @login_required
    def projector_power_remove():
        return answer(lambda data: projectors().remove(str(data.get('id', ''))))
