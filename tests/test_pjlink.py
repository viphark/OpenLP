"""Turning projectors on and off: against a stand-in projector that speaks PJLink (no OpenLP needed)."""
import hashlib
import json
import socketserver
import threading
import time

import pytest

from sunday_prep.lib import pjlink


class Stand:
    """A projector: its password, and what it answers to each command."""

    def __init__(self, password='', answers=None, greeting=None):
        self.password, self.got = password, []
        self.answers = dict({'POWR ?': '0', 'ERST ?': '000000', 'LAMP ?': '100 0', 'POWR 1': 'OK', 'POWR 0': 'OK'},
                            **(answers or {}))
        stand = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                hello = greeting or ('PJLINK 1 abc123' if stand.password else 'PJLINK 0')
                self.wfile.write((hello + '\r').encode())
                login = hashlib.md5(('abc123' + stand.password).encode()).hexdigest() if stand.password else ''
                while True:
                    line = b''
                    while not line.endswith(b'\r'):
                        byte = self.rfile.read(1)
                        if not byte:
                            return
                        line += byte
                    line = line.decode().strip()
                    if not line.startswith(login + '%1'):
                        self.wfile.write(b'PJLINK ERRA\r')
                        return
                    command = line[len(login) + 2:]
                    login = ''
                    stand.got.append(command)
                    self.wfile.write(f'%1{command[:4]}={stand.answers[command]}\r'.encode())

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def stand():
    made = []

    def make(*args, **kwargs):
        made.append(Stand(*args, **kwargs))
        return made[-1]
    yield make
    for one in made:
        one.server.shutdown()
        one.server.server_close()


def test_status_without_a_password(stand):
    one = stand(answers={'POWR ?': '1', 'ERST ?': '010020', 'LAMP ?': '2345 1 10 0'})
    assert pjlink.read_status('127.0.0.1', port=one.port) == {
        'power': 'on', 'faults': ['lamp', 'filter'], 'lamp_hours': 2345}


def test_password_goes_with_the_first_command_only(stand):
    one = stand('hall')
    assert pjlink.read_status('127.0.0.1', 'hall', one.port)['power'] == 'off'
    pjlink.switch('127.0.0.1', True, 'hall', one.port)
    assert one.got == ['POWR ?', 'ERST ?', 'LAMP ?', 'POWR 1']


@pytest.mark.parametrize('given, words', [('', 'wants its PJLink password'), ('wrong', 'didn\'t accept that password')])
def test_password_missing_or_wrong(stand, given, words):
    with pytest.raises(pjlink.PJLinkError, match=words):
        pjlink.read_status('127.0.0.1', given, stand('hall').port)


def test_busy_and_things_that_arent_projectors(stand):
    with pytest.raises(pjlink.PJLinkError, match='warming up or cooling down'):
        pjlink.switch('127.0.0.1', False, port=stand(answers={'POWR 0': 'ERR3'}).port)
    with pytest.raises(pjlink.PJLinkError, match='isn\'t a PJLink projector'):
        pjlink.read_status('127.0.0.1', port=stand(greeting='220 mail server').port)
    # a projector without a lamp or fault report (lasers) still shows if it's on
    seen = pjlink.read_status('127.0.0.1', port=stand(answers={'ERST ?': 'ERR1', 'LAMP ?': 'ERR1'}).port)
    assert seen == {'power': 'off', 'faults': [], 'lamp_hours': None}


@pytest.mark.parametrize('host', ['', '8.8.8.8', 'http://192.168.1.5', '192.168.1.5/x', 'a b'])
def test_only_addresses_on_this_network(host):
    with pytest.raises(pjlink.PJLinkError):
        pjlink.local_address(host)


def test_nothing_there():
    with pytest.raises(pjlink.PJLinkError, match='mains power'):
        pjlink.read_status('127.0.0.1', port=9)


def test_list_is_kept_without_showing_the_password(tmp_path, stand):
    one = stand('hall')
    path = tmp_path / 'x' / 'projectors.json'
    projectors = pjlink.Projectors(path)
    with pytest.raises(pjlink.PJLinkError):
        projectors.add('Hall', '127.0.0.1', 'wrong', one.port)
    assert not path.exists()  # one that didn't answer isn't kept
    shown = projectors.add(' Main  hall ', '127.0.0.1', 'hall', one.port)['projectors']
    assert [p['name'] for p in shown] == ['Main hall'] and shown[0]['power'] == 'off'
    assert 'password' not in json.dumps(shown)
    again = pjlink.Projectors(path)
    projector_id = again.describe()['projectors'][0]['id']
    assert again.switch(projector_id, True)['projectors'][0]['power'] == 'warming'
    assert one.got[-1] == 'POWR 1'
    # the same address again: changed, not listed twice
    assert len(again.add('Renamed', '127.0.0.1', 'hall', one.port)['projectors']) == 1
    assert again.remove(projector_id)['projectors'] == []


def test_openlps_projectors_are_listed_once_and_asked_in_the_background(tmp_path, stand):
    one = stand(answers={'POWR ?': '1'})
    there = [{'id': 'openlp-1', 'name': 'Foyer', 'host': '127.0.0.1', 'port': one.port, 'password': '',
              'from_openlp': True}]
    projectors = pjlink.Projectors(tmp_path / 'p.json', lambda: there)
    assert projectors.describe(refresh=True)['projectors'][0]['power'] in ('asking', 'on')
    end = time.time() + 5
    while projectors.describe()['projectors'][0]['power'] != 'on' and time.time() < end:
        time.sleep(0.02)
    assert projectors.describe()['projectors'][0]['power'] == 'on'
    with pytest.raises(pjlink.PJLinkError, match='set up in OpenLP'):
        projectors.remove('openlp-1')
    projectors.add('Mine', '127.0.0.1', '', one.port)
    assert [p['name'] for p in projectors.describe()['projectors']] == ['Mine']
