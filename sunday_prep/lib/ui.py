"""
Sunday Prep's windows: "Add song from text" and the song library report.

Written without Qt enum values so the same code runs on PyQt5 (OpenLP 3.1.x) and PySide6 (newer OpenLP).
"""
import sys

from .lyrics import parse_lyrics

if 'PySide6' in sys.modules:
    from PySide6 import QtGui, QtWidgets
else:
    from PyQt5 import QtGui, QtWidgets

HELP = ('Paste the song here. From a photo on Android: open the photo, tap Lens, then Text, Select all, Copy, '
        'and paste it into the group chat; then copy that message on this computer.\n\n'
        'Headings like "Verse 1", "Chorus", "Bridge" are recognised. Chord lines and "x2" notes are removed.')


class AddSongDialog(QtWidgets.QDialog):
    """Paste lyrics, see how they'll be split, fix anything, then add the song to the library."""

    def __init__(self, parent, find_existing, save_song):
        super().__init__(parent)
        self.find_existing = find_existing
        self.save_song = save_song
        self.parsed = None
        self.title_typed = False
        self.saved_title = None
        self.setWindowTitle('Add song from text')
        self.resize(900, 620)

        layout = QtWidgets.QVBoxLayout(self)
        help_label = QtWidgets.QLabel(HELP)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)

        title_row = QtWidgets.QHBoxLayout()
        title_row.addWidget(QtWidgets.QLabel('Title:'))
        self.title_edit = QtWidgets.QLineEdit()
        self.title_edit.setPlaceholderText('Found automatically from the first line; type to change it')
        self.title_edit.textEdited.connect(self._title_edited)
        title_row.addWidget(self.title_edit)
        layout.addLayout(title_row)

        panes = QtWidgets.QHBoxLayout()
        left = QtWidgets.QVBoxLayout()
        left.addWidget(QtWidgets.QLabel('Pasted lyrics (you can edit them here):'))
        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.textChanged.connect(self.refresh)
        left.addWidget(self.text_edit)
        right = QtWidgets.QVBoxLayout()
        right.addWidget(QtWidgets.QLabel('How it will be added:'))
        self.preview = QtWidgets.QPlainTextEdit()
        self.preview.setReadOnly(True)
        right.addWidget(self.preview)
        panes.addLayout(left)
        panes.addLayout(right)
        layout.addLayout(panes)

        self.notes_label = QtWidgets.QLabel()
        self.notes_label.setWordWrap(True)
        layout.addWidget(self.notes_label)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton('Cancel')
        self.cancel_button.clicked.connect(self.reject)
        self.add_button = QtWidgets.QPushButton('Add to library')
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(self.on_add)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.add_button)
        layout.addLayout(buttons)
        self.refresh()

    def _title_edited(self, _text):
        self.title_typed = True
        self.refresh()

    def refresh(self):
        title = self.title_edit.text() if self.title_typed else ''
        self.parsed = parse_lyrics(self.text_edit.toPlainText(), title=title)
        if not self.title_typed:
            self.title_edit.setText(self.parsed.title)
        self.preview.setPlainText(self.parsed.preview() if self.parsed.verses else '')
        self.notes_label.setText('\n'.join(f'• {note}' for note in self.parsed.notes)
                                 if self.text_edit.toPlainText().strip() else '')
        self.add_button.setEnabled(bool(self.parsed.verses and self.parsed.title))

    def on_add(self):
        parsed = self.parsed
        parsed.title = self.title_edit.text().strip()
        existing = self.find_existing(parsed.title)
        if existing and not ask(self, 'Song already in library',
                                f'There is already a song called "{existing[0]}" in the library.\n\n'
                                f'Add this one as well?', 'Add anyway', 'Go back'):
            return
        try:
            self.save_song(parsed)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, 'Add song', f'The song could not be added ({error}).')
            return
        self.saved_title = parsed.title
        self.accept()


def ask(parent, title, text, yes_text, no_text) -> bool:
    box = QtWidgets.QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    yes = box.addButton(yes_text, QtWidgets.QMessageBox.AcceptRole)
    box.addButton(no_text, QtWidgets.QMessageBox.RejectRole)
    box.exec()
    return box.clickedButton() is yes


class ReportDialog(QtWidgets.QDialog):
    def __init__(self, parent, title, text, saved_to=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 600)
        layout = QtWidgets.QVBoxLayout(self)
        if saved_to:
            label = QtWidgets.QLabel(f'Also saved to: {saved_to}')
            label.setWordWrap(True)
            layout.addWidget(label)
        view = QtWidgets.QPlainTextEdit(text)
        view.setReadOnly(True)
        layout.addWidget(view)
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        copy_button = QtWidgets.QPushButton('Copy')
        copy_button.clicked.connect(lambda: QtGui.QGuiApplication.clipboard().setText(text))
        close_button = QtWidgets.QPushButton('Close')
        close_button.clicked.connect(self.accept)
        buttons.addWidget(copy_button)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
