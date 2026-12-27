# OpenLP add-ons for our Sunday services

## Sunday Prep

An OpenLP plugin that fills the weekly service from a shared folder in one click
(**Tools → Sunday Prep → Prepare this Sunday**):

- **Walk-in announcement loop** from the images in `Sunday/Announcements`, set to loop automatically when it goes
  live.
- **Sermon slides** from the newest PDF in `Sunday/Sermon`. No PowerPoint, AirDrop or USB stick needed.
- **Closing loop** (optional) from the images in `Sunday/Closing`.
- **Giving loop** (optional) from the images in `Sunday/Giving` (tithes & offerings, building fund), placed just before the template's own Tithes & Offerings item the first time.
- **Your own folders:** any other folder (e.g. `Sunday/Communion`) becomes its own item, placed before the template item with the same name.
- **Prepare weeks ahead:** date-named sub-folders (`Communion/29 November 2026`) are used on that Sunday only; images named `... until 6 December 2026` expire by themselves.
- **Worship videos:** `.mp4` files in `Sunday/Worship videos` (e.g. `.../Afternoon`) become one media item each, replaced as a block every week.
- **Per service:** `Morning`/`Afternoon` sub-folders inside any folder are used only for that service.
- **Automatic templates:** opening a file named `... Template` (e.g. `Morning Service Template`) prepares it and saves `Morning, 29 November 2026` next to it.
- **Add song from text:** paste lyrics (e.g. copied from a photo of a chord sheet with Google Lens) and it's split
  into verses and choruses with the verse order worked out; chord lines and "x2" notes are removed.
- **New songs folder:** `.txt` files in `Sunday/New songs` are added to the library during Prepare.
- **Keep OpenLP in the background during loops:** stops a looping item bringing OpenLP to the front of the Mac on every slide change (switchable).
- **Presenter remote:** Left/Right and Page Up/Down change slides of the live item (OpenLP uses them for service items), except in text boxes and dialogs (switchable).
- **Videos stay on screen (Mac):** the live video window no longer hides when another app is clicked (switchable).
- **Abundant Life Live screen:** a modern control screen in Google Chrome (service flow, pre-roll, big live slide, up next, ⌘F quick find, libraries, timers; light or dark, resizable columns, panels you can hide) driving OpenLP through its own web server: Tools → Sunday Prep → Open Abundant Life Live.
- **Full control from ALLive:** move, copy, group, rename, time and undo anything in the service flow; write and edit songs
  with live slides, earlier versions and "this service only" words; Bible passages from several chapters in up to three
  versions, found by reference or by words, with editable slides and saved looks.
- **Click for the band:** a musician's own laptop says each song's name in the in-ears, then plays a click at the tempo
  saved with the song. A song list, big beat numbers for a drummer, and names in your own recorded voice.
- **Add Bibles from ALLive:** free public domain ones from eBible.org, or a file the church may use (OSIS, Zefania, OpenSong,
  USFX, USFM, verse-per-line, or a Bible from another OpenLP).
- **Print the order of service** with times, notes and, if wanted, the words.
- **Projector power:** turn networked (PJLink) projectors on and off, and see lamp hours and faults.
- **Live camera on the projector** (in the desktop app): a USB camera or HDMI capture box; the next slide replaces it.
- **Songs from and to other programs:** import from SongSelect, ProPresenter 4 to 7, EasyWorship, OpenSong, OpenLyrics,
  ChordPro or another OpenLP, seeing what is found (and what the library already has) before it's added; export as
  OpenLyrics or plain text; and find songs that are in the library twice by their words, in English and Khmer.
- **Design themes in ALLive:** from scratch, with a picture, a video or a moving background made on the spot, Khmer and
  English fonts, and the words in any part of the screen; or describe a look and choose from three designs by Claude.
- **Keep computers the same:** songs, custom slides, themes, Bible looks and services stay the same on every computer
  through a folder in the church's own iCloud Drive, Dropbox or OneDrive. No server; both versions are kept when two
  people change the same thing.
- **Projector in Chrome (optional):** Chrome draws the projector picture with OpenLP's own display code (themes, transitions, blank, images, videos), with OpenLP's window hidden underneath; steps aside for Keynote/PowerPoint. Plus a **confidence monitor** page, with speaker notes beside the slide.
- **MC screen:** a second monitor (or an iPad) for the MC: the topics of each part, the words of one point at a time, and the time left.
- **Ask Claude (optional):** volunteer help from the cheat sheet, set list → service, photo of a song sheet → song, and first-draft Khmer translations, through the Claude API with the key kept in OpenLP's settings.
- **Black between videos (Mac):** keeps the projector black instead of showing the desktop between videos (switchable).
- **Check song library:** a read-only to-do list of songs with no verse order, overlong verses, chords or "x2" in
  the lyrics, missing CCLI details or duplicate titles.

It updates the items in place each week, so they stay where you put them in your template. It warns about the
usual Sunday-morning problems: a missing sermon, last week's PDF, or a PowerPoint sent instead of a PDF.

**Install:** see [docs/INSTALL-iMac.md](docs/INSTALL-iMac.md). Needs OpenLP 3.1.0 or newer.

### How it works

| File | Job |
|---|---|
| `sunday_prep/sundayprepplugin.py` | The plugin: Tools menu, settings, summary pop-up |
| `sunday_prep/lib/folders.py` | Decides which files to use (no OpenLP code, easy to test) |
| `sunday_prep/lib/builder.py` | Decides where items go in the service and whether to add or update |
| `sunday_prep/lib/openlp_items.py` | Builds the items using OpenLP's own Images and Presentations plugins |
| `sunday_prep/lib/live_api.py` | The Live screen's extra web endpoints (`/api/sunday-prep/…`) and opening it in Chrome |
| `sunday_prep/lib/projector.py` | Records what OpenLP draws on the projector so Chrome can replay it; hides OpenLP's window while Chrome is in charge |
| `sunday_prep/lib/sync_core.py` | The rules for keeping computers the same: versions, conflicts, safety stops (no OpenLP code) |
| `sunday_prep/lib/sync.py` | Syncs OpenLP's songs, slides, themes and services by those rules |
| `sunday_prep/lib/bible_files.py` | Reads Bible files of every kind and keeps them as a small database (no OpenLP code) |
| `sunday_prep/lib/pjlink.py` | Turning networked projectors on and off (no OpenLP code) |
| `sunday_prep/lib/camera.py` | Which live camera is on the projector; the app's projector window opens it |
| `sunday_prep/lib/bible_add.py` | Adding and removing Bibles from the Live screen |
| `sunday_prep/lib/song_files.py` | Reads and writes other programs' song files (no OpenLP code) |
| `sunday_prep/lib/song_duplicates.py` | Finds double songs by their words (no OpenLP code) |
| `sunday_prep/lib/song_add.py` | Importing, exporting and tidying up songs from the Live screen |
| `sunday_prep/lib/claude.py` | The Ask Claude features (Claude API over HTTPS) |
| `sunday_prep/lib/theme_design.py` | The theme designer: checks a design, saves it as an OpenLP theme, asks Claude for designs |
| `sunday_prep/live/motion.js` | Draws moving backgrounds and saves them as looping videos (no OpenLP code) |
| `sunday_prep/live/` | The Live screen itself (HTML, CSS, JavaScript), copied into OpenLP's `stages` folder |
| `sunday_prep/lib/lyrics.py` | Turns pasted lyrics into verses, chorus, bridge and a verse order (no OpenLP code) |
| `sunday_prep/lib/library_check.py` | The song library report (no OpenLP code) |
| `sunday_prep/lib/openlp_songs.py` | Reads/adds songs using OpenLP's own song import code |
| `sunday_prep/lib/ui.py` | The "Add song from text" and report windows |

It doesn't change OpenLP itself. It's loaded from OpenLP's community plugins folder and can be switched off in
Settings → Manage Plugins.

### Tests

```
pip install pytest
pytest tests/test_folders.py tests/test_builder.py tests/test_lyrics.py tests/test_library_check.py  # no OpenLP needed
```

Against a real OpenLP source tree (tested with 3.1.2 and 3.1.5, PyQt5):

```
OPENLP_SRC=/path/to/openlp pytest tests/                    # + integration tests
OPENLP_SRC=/path/to/openlp xvfb-run python tests/e2e_openlp.py /tmp/sp-e2e   # starts real OpenLP end-to-end
OPENLP_SRC=/path/to/openlp python tests/e2e_sync.py /tmp/sp-sync              # two OpenLPs sharing one folder
```

The end-to-end script starts OpenLP with the plugin installed, opens a template, runs Prepare this Sunday twice,
saves and reopens the service, sends the announcements live, and checks they loop by themselves. It also imports
a song from the New songs folder, adds one through the paste window, checks OpenLP's Songs search finds both with
the right slide order, and runs the library check.
