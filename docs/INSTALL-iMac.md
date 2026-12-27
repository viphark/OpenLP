# Installing Sunday Prep on the sound desk iMac

About 20 minutes, once. Do it on a weekday, not Sunday morning.

## 1. Check the OpenLP version

Open OpenLP, then **OpenLP menu → About OpenLP** (or **Help → About**).

- **3.1.0 or newer** → carry on.
- **3.0.x or older** → update OpenLP first from openlp.org/download. Sunday Prep needs 3.1.0+.
  A 2015 iMac runs up to macOS Monterey (12); check the download page says your macOS is supported before
  updating.

## 2. Back up OpenLP's data

1. Quit OpenLP.
2. In Finder press **⌘⇧G** and paste: `~/Library/Application Support/openlp`
3. Copy the whole `openlp` folder to a USB stick or another drive. This is your song library, themes and settings.

## 3. Set up the shared Sunday folder

> **Church iMac (mid-2015, macOS Big Sur 11.7.10, OpenLP 3.1.5):** Big Sur is the newest macOS this iMac can run,
> and Google Drive for desktop needs Monterey 12.1 or newer, so it can't be installed. Use a plain folder instead
> (e.g. Documents → Sunday) and get files into it by iCloud Drive, by downloading them from drive.google.com, or by
> AirDrop/USB. Sunday Prep works the same with any folder. Steps 1–3 below apply to newer Macs.

1. Install **Google Drive for desktop** on the iMac (google.com/drive/download) and sign in with the church Google
   account that owns the shared folder. Check the download page supports your macOS version.
2. In Google Drive (in a browser is fine), create a folder called **Sunday** and share it with the people who send
   slides (worship leader, preachers, whoever makes announcements).
3. On the iMac, find the folder in Finder under **Google Drive → My Drive → Sunday**. Right-click it and choose
   **Offline access → Available offline**, so the files are on the iMac even if the internet drops on Sunday.

Sunday Prep creates these folders inside it for you (step 5):

| Folder | What goes in it | Shown as |
|---|---|---|
| `Announcements` | Announcement images (PNG or JPG, e.g. from Canva). Number them to set the order: `1 Youth camp.png`, `2 Picnic.png` | Walk-in loop |
| `Sermon` | This week's sermon slides **as a PDF** (in PowerPoint or Keynote: File → Export → PDF) | Sermon slides |
| `Giving` | Optional. Tithes & offerings, building fund and other giving images, numbered to set the order | Giving loop (placed just before your template's *Tithes & Offerings* item) |
| `Closing` | Optional. Images for a looping closing slide | Closing loop |
| `New songs` | Optional. New songs as `.txt` files (e.g. SongSelect text downloads) | Added to the song library |

Old announcements: just delete or move them out of the folder. Whatever is in the folder is what shows.

## 4. Copy the plugin in

1. Download this repository (green **Code** button → **Download ZIP**) and unzip it.
2. In Finder press **⌘⇧G** and paste: `~/Library/Application Support/openlp/Data`
3. In there, create a folder `contrib`, and inside that a folder `plugins` (skip if they exist).
4. Copy the **`sunday_prep`** folder from the download into `plugins`, so you end up with:

```
~/Library/Application Support/openlp/Data/contrib/plugins/sunday_prep/sundayprepplugin.py
```

This location is fixed: OpenLP always looks here, even if you've moved OpenLP's data folder in its settings.

## 5. Switch it on

1. Start OpenLP.
2. **Settings → Manage Plugins** → select **Sunday Prep** → set it to **Active** → OK.
3. **Tools → Sunday Prep → Choose Sunday folder…** → pick the **Sunday** folder from step 3.
4. Optional: **Tools → Sunday Prep → Set loop timing…** (seconds per announcement; default 8).

## 6. First run: put the items where you want them (once)

1. Put a test image in `Announcements` and a test PDF in `Sermon`.
2. Open your usual Sunday template.
3. **Tools → Sunday Prep → Prepare this Sunday.** A summary pops up.
4. Three new items appear, all starting with **"Sunday Prep:"**:
   - *Sunday Prep: Announcements* (added at the top)
   - *Sunday Prep: Sermon (…)* (added just before the last item)
   - *Sunday Prep: Closing loop* (added at the end, only if the `Closing` folder has images)
5. Drag each one to where it belongs, for example announcements before *Welcome to Sunday* and the sermon after
   communion.
6. **Save over your template** (File → Save).

From now on Sunday Prep finds these items by name and updates them **in the same place** every week.
Don't rename them: if the title no longer starts with "Sunday Prep:", it will add a new one instead.

## Every Sunday

1. Open the template.
2. **Tools → Sunday Prep → Prepare this Sunday.**
3. Read the summary. It warns you if, for example:
   - there's no sermon PDF,
   - the sermon PDF looks like last week's,
   - someone sent a PowerPoint/Keynote file instead of a PDF,
   - there are two PDFs in the Sermon folder.
4. **File → Save As** with the date, as you do now.

When the announcement item goes live it **starts looping by itself** at the set timing.

## New songs

**From a photo of a lyric sheet** (most common). See [WORSHIP-LEADER-new-songs.md](WORSHIP-LEADER-new-songs.md)
for the worship leader's side.

1. The worship leader pastes the song's text into the group chat (copied from his photo with Google Lens).
2. On the iMac, copy that message.
3. **Tools → Sunday Prep → Add song from text…** → paste.
4. Check the right-hand side: title, verse order and each part (chord lines and "x2" are removed
   automatically). Fix anything in the left-hand box or the title, then **Add to library**.

**From a text file:** put `.txt` files in the `New songs` folder. **Prepare this Sunday** adds them to the library
and moves the files into `New songs/Imported`. Songs already in the library (same title) are skipped and listed
in the summary.

Either way, the new song is a normal OpenLP song: find it in the Songs list to check the slides or edit it.

## Tidying the song library

**Tools → Sunday Prep → Check song library** lists songs that need attention. It doesn't change anything:
- no verse order (choruses only show once)
- verses too long for one slide (add `[---]` where it should split)
- "x2", "Repeat chorus" or chord letters typed into the lyrics (they show on screen)
- missing CCLI number or copyright (gaps in CCLI reports)
- two songs with the same title

The list is also saved as `Song library check.txt` in the Sunday folder, so you can work through it from any
computer or phone. Run it again any time to see what's left.

## Morning and afternoon services: automatic

Name your templates so they end in **Template**, e.g. **Morning Service Template** and **Afternoon Service
Template**. Opening one then:
1. runs **Prepare this Sunday** on it, and
2. saves the result next to it as **Morning, 29 November 2026** (or **Afternoon, …**), for the coming Sunday.

The template itself is never changed. If this week's file already exists, you're asked whether to replace it or
open the existing one. If Prepare had to add brand-new items, it doesn't save, so you can arrange them and save over
the template first.

To edit a template, untick **Tools → Sunday Prep → Prepare and save automatically when a template opens** first,
and tick it again when you're done.

**A different theme for each service** is built into OpenLP; no Sunday Prep needed:
1. **Settings → Configure OpenLP → Themes** → set **Theme level** to **Service level** → OK.
2. Open the Morning template (with the automatic option unticked). In the **Service** panel, pick its theme from the
   theme drop-down at the top, then **File → Save**.
3. Do the same for the Afternoon template with its theme.
Each service file remembers its theme, and the weekly copies keep it.

## Different slides for the Morning and Afternoon services

In any folder (Announcements, Sermon, Giving, Closing, Communion…), make sub-folders named **Morning** and
**Afternoon**. Their images are used only in that service; images directly in the folder are used in both. They
combine with dates, e.g. `Communion/Afternoon/29 November 2026`. The service is worked out from the file name
(the part before "Service Template", or before the comma in "Morning, 29 November 2026").

## Worship videos (e.g. afternoon Khmer karaoke)

`.mp4`, `.m4v` and `.mov` files in **Worship videos** (or **Worship videos/Afternoon** for the afternoon only) become
one item each, in file-name order, as a block that is swapped for the new week's videos in the same place. The first
time, the block is added just before the last item and the service is not saved automatically: move the block where
the songs go, **File → Save** the template, and open the template again. Videos need OpenLP's **Media** plugin to be
Active (Settings → Manage Plugins). They are packed into each weekly `.osz`, which makes those files bigger.

## Preparing weeks ahead

- A folder named with a date inside any Sunday folder (e.g. `Communion/29 November 2026`) is used on that Sunday
  only. Dates can be written `29 November 2026`, `29 Nov 2026`, `2026-11-29` or `29-11-2026`.
- An image named with "until" and a date (e.g. `Youth camp until 6 December 2026.png`) stops showing after that day.
- Any other folder you create in the Sunday folder (e.g. `Communion`) becomes its own item, placed just before the
  template item with the same name the first time.

## The Abundant Life Live screen (Google Chrome)

A cleaner control screen for Sunday mornings, in its own Google Chrome window. OpenLP still runs and still puts
everything on the projector; the Live screen just drives it.

1. **Switch on OpenLP's web server (once):** Settings → Configure OpenLP → **Remote**. Leave the port at **4316**.
   If "User authentication" is ticked, the Live screen asks for that user name and password once.
2. **Open it:** **Tools → Sunday Prep → Open Abundant Life Live**. It opens in its own Chrome window.
   (Or type `http://localhost:4316/stage/abundant-life/` in Chrome.)
3. **Dock icon (once):** in that Chrome window, click the ⋮ menu → **Cast, save and share → Install page as app**
   (older Chrome: **More tools → Create shortcut… → Open as window**). Drag the new Abundant Life icon to the Dock.
   OpenLP must be open before you click it.
4. **From another computer or iPad on the church Wi-Fi:** use the Mac's address instead of `localhost`
   (Settings → Remote shows it), e.g. `http://192.168.1.20:4316/stage/abundant-life/`.

Chrome no longer updates on Big Sur, but the copy already installed keeps working. Test the Live screen at a
rehearsal before using it on a Sunday; OpenLP's own window is always there as a fallback.

## The projector in Chrome (optional, try at a rehearsal first)

Instead of OpenLP's own projector window, Chrome can draw the projector picture, using OpenLP's own display code
so it looks the same: themes, transitions, blank, images and videos. OpenLP still decides what's on screen.

1. Install Google Chrome if it isn't there, and connect the projector (Chrome only opens when there's a second
   screen).
2. **Tools → Sunday Prep → Show the projector in Chrome** (tick it). A full-screen Chrome window opens on the
   projector, and OpenLP's own projector window becomes invisible underneath it.
3. To go back: untick it, or press ⌘Q in the projector Chrome window. OpenLP's own window comes back within a
   second.
4. **Keynote or PowerPoint** sermon slides: when one goes live, the projector Chrome window steps aside so Keynote
   can show; it comes back when the next song or image goes live. Setting it up, and how NEXT and BACK play the
   animations: see "PowerPoint and Keynote with animations" in the operator's cheat sheet.

**Confidence monitor:** **Tools → Sunday Prep → Open confidence monitor** opens a page with the current words big
and the next line in amber, for a screen facing the stage. From an iPad or another computer on the church Wi-Fi:
`http://<the Mac's address>:4316/stage/abundant-life/confidence.html`.

**MC screen:** **Tools → Sunday Prep → Open MC screen**, or `mc.html` in place of `confidence.html` in that address:
the order of service and the words for the MC. See "The MC screen and speaker notes" in the operator's cheat sheet.

## Keep several computers the same (songs, services, themes)

ALLive keeps its own folder, **ALLive Sync**, in a cloud folder that all the computers have. It needs ALLive on each
computer, and one cloud service that runs on all of them:

- **iCloud Drive** is built into every Mac, including the Big Sur iMac, and there is iCloud for Windows. Sign in to the
  same Apple Account on each computer, or share the *ALLive Sync* folder with the others' accounts (**can make
  changes**).
- **Dropbox** or **OneDrive** work the same way. Check that the app still supports each computer's system.
- **Google Drive for desktop** doesn't run on the Big Sur iMac.

1. Start on the computer with the best song library (usually the church iMac). In ALLive: Settings (the cog) →
   **Keep computers the same → Set it up…**
2. Choose the cloud folder, check the computer's name and the folder its services are in, and press **Start**. If the
   Mac asks whether OpenLP may use files in that folder, press **OK**. A backup of the songs is made first.
3. Wait until the cloud app has uploaded everything.
4. On the next computer, wait until **ALLive Sync** has arrived, then do the same. The folder says *Already used by
   another computer*: choose it. The two libraries are put together; nothing is deleted.

Don't move, rename or tidy anything inside *ALLive Sync*. On a Mac with **Optimise Mac Storage** on, right-click the
folder in Finder and choose **Keep Downloaded** if the menu has it.

The words of your songs are in that folder, so share it only with your team.

## Ask Claude (optional, needs the internet)

The Live screen has an **Ask Claude** panel: volunteers can ask how to do something, paste the worship leader's set
list to add the songs, turn a photo of a song sheet into a song, or get a first Khmer translation of a song.

1. Create an API key: sign in at **platform.claude.com** (a Claude Console account, separate from a claude.ai
   subscription; add a little credit under Billing), then **API keys → Create key**, and copy it.
2. In OpenLP: **Tools → Sunday Prep → Claude API key…**, paste it, OK.

The key stays in OpenLP's settings on this Mac; the Live screen never sees it. Each question costs a few cents at
most. It's capped at about 40 questions in any 10 minutes. If Claude declines something by mistake, the request is automatically retried on another Claude model.
To switch it off, open the same menu and clear the box.

Khmer drafts are a starting point: always have a Khmer speaker check them before Sunday.

## If something goes wrong

- **The Sunday Prep menu isn't there:** check step 4's path exactly, then Settings → Manage Plugins.
- **"plugin is switched off":** Settings → Manage Plugins, make Images, Presentations and Songs Active.
- **The announcement loop stopped by itself:** this happens in OpenLP whenever the projector screen is reconnected or reloaded. Double-click the Announcements item again (or click Play Slides in the Live panel). Switching the projector on before starting OpenLP avoids it.
- **OpenLP keeps jumping to the front while a loop plays:** that's OpenLP raising its projector window on every slide change. Sunday Prep stops this while a loop is playing; check **Tools → Sunday Prep → Keep OpenLP in the background during loops** is ticked. If other windows ever appear on the projector over the slides, untick it.
- **Presenter remote changes service items instead of slides:** tick **Tools → Sunday Prep → Presenter remote: arrow keys change slides**, and make sure OpenLP is the active app (click on it once).
- **A video vanishes from the projector when you click another app:** tick **Keep videos on screen when using other apps** and restart OpenLP once.
- **The desktop flashes on the projector between videos:** tick **Tools → Sunday Prep → Keep the projector black between videos**. Also set the projector's desktop picture to solid black (System Preferences → Desktop & Screen Saver, on the projector's screen) as a backup.
- **A .pptx says "not supported" in Presentations:** install Keynote (free) or PowerPoint, then Settings → Configure OpenLP → Presentations → tick it, and restart OpenLP.
- **Keynote slides don't start on the projector:** System Preferences → Security & Privacy → Privacy → Accessibility: tick OpenLP. If macOS asks whether OpenLP may control Keynote, say yes.
- **Sermon PDF won't load:** drag the PDF into the service by hand as usual. Check Settings → Presentations has
  PDF enabled.
- **The Live screen says "Not connected":** OpenLP is closed, or Settings → Remote is off, or the port isn't 4316. Open OpenLP, then reload the page (⌘R).
- **The Live screen won't open from the Tools menu:** open Chrome and type `http://localhost:4316/stage/abundant-life/`.
- **The projector shows Chrome's address bar or the desktop:** untick Tools → Sunday Prep → Show the projector in Chrome; OpenLP's own window takes over again.
- **Ask Claude says the key isn't working:** check the key in Tools → Sunday Prep → Claude API key…, and that the Console account has credit.
- **Turn it off completely:** Settings → Manage Plugins → Sunday Prep → Inactive. Your services keep working;
  items it already created are ordinary OpenLP image/presentation items.
- **Remove it:** quit OpenLP and delete the `sunday_prep` folder from step 4.
