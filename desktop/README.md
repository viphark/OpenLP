# Abundant Life Live — desktop app

Abundant Life Live as its own program on the Mac and Windows, with OpenLP running behind it.

- **Live screen** in its own window: no browser, its own icon in the Dock or taskbar.
- **Projector**, **stage screen** and **MC screen** drawn by the app, full screen on the displays you pick (Screens menu).
  OpenLP still holds the service and decides what is live; while the app's projector is running, OpenLP hides
  its own projector window. If the app is closed or freezes, OpenLP shows its own projector again within 3 seconds.
- **Waiting for OpenLP** screen until OpenLP answers, with a button to start OpenLP.

It needs OpenLP 3.1 on the same computer (free from openlp.org). **The app brings the Sunday Prep plugin with it**
and puts it into OpenLP by itself, so installing a new version of the app updates the plugin too.

- **OpenLP stays out of sight.** The app starts OpenLP if it isn't running and keeps OpenLP's own window hidden;
  volunteers only see Abundant Life Live. *File → Show OpenLP window* brings it back (e.g. to import a Bible).
  If the app is closed or stops answering, OpenLP's window comes back by itself within about 12 seconds.

- **Updates itself.** Every few hours the app looks for a new version, downloads it in the background and asks:
  *Restart now* or *When I quit*. Nothing changes during a service unless you say so. The new version brings the
  newest Sunday Prep plugin with it. *Abundant Life Live → Check for updates…* (Mac) or *Help → Check for updates…*
  (Windows) checks straight away; untick *Update automatically* to stop it. The app must be in **Applications**
  on the Mac to replace itself.

## Install

**First time on a computer:** install OpenLP (openlp.org) and open it once, then install this app (below). The app
adds Sunday Prep; quit OpenLP and open the app, and from then on only the app is needed.

### Mac (church iMac on Big Sur, or a newer Mac)

1. Download the zip for your Mac: **mac-x64** for Intel Macs (the 2015 iMac), **mac-arm64** for Apple Silicon (M1–M5).
2. Double-click the zip and drag **Abundant Life Live** into **Applications**.
3. The app is not signed with an Apple certificate yet, so macOS calls it "damaged" the first time. Open
   **Terminal** and paste:

   ```
   xattr -cr "/Applications/Abundant Life Live.app"
   codesign --force --deep --sign - "/Applications/Abundant Life Live.app"
   ```

   (The second line is only needed on Apple Silicon Macs for builds made off a Mac. It is harmless on Intel.)
4. Open it from Applications. Keep it in the Dock: right-click its icon → *Options → Keep in Dock*.

### Windows

1. Run **Abundant-Life-Live-Setup-x.y.z.exe** (from the GitHub Actions build), or unzip the Windows zip anywhere and
   run **Abundant Life Live.exe**.
2. Windows SmartScreen may warn about an unknown publisher: click **More info → Run anyway**.

## Using it

| Menu | What it does |
| --- | --- |
| File → OpenLP address and start-up… | OpenLP's computer and port (normally `localhost` and `4316`), and whether to start OpenLP when the app opens |
| File → Start OpenLP | Starts OpenLP if it isn't running |
| File → Show OpenLP window | OpenLP's own window, for rare jobs like importing a Bible |
| File → Keep OpenLP hidden behind this app | On: only this app is seen (OpenLP comes back if the app stops) |
| View → Bigger / Smaller / Actual size | Zoom the Live screen (remembered) |
| Screens → Projector → *display* | The app draws the projector full screen on that display |
| Screens → Stage screen → *display* | The words-now-and-next stage screen on that display |
| Screens → MC screen → *display* | The order of service and the MC's words on that display |
| Screens → Turn projector, stage and MC screens off (⌘⇧P / Ctrl+Shift+P) | OpenLP draws the projector again |

Each display holds one of the three: picking the stage screen for the projector's display moves the projector off it.
The choices are remembered for that computer. Unplug the projector and its window closes; plug it back in and
it comes back.

## For developers

```
cd desktop
npm install
npm start                      # needs OpenLP running with the Sunday Prep plugin
npm run dist:mac               # dist/Abundant-Life-Live-<version>-mac-{x64,arm64}.zip (works from Linux too)
npx electron-builder --win zip --x64 -c.win.signAndEditExecutable=false   # Windows zip from Linux (no installer)
```

The Windows installer (`npm run dist:win`) needs Windows, or Wine on Linux. The GitHub Actions workflow
`.github/workflows/desktop-app.yml` builds the Mac zips and the Windows installer on real machines; run it from the
Actions tab and download the results from the run's *Artifacts*.

**Publishing an update:** raise `version` in `package.json` and merge into `main`. The workflow builds the apps
and, when that version has no release yet, publishes release `allive-v<version>` with the Mac zips and the Windows
installer; every installed app finds it within a few hours (`src/updater.js`). The apps read the releases of the
repository named in `updater.js` (`REPO`), which is public. (Actions → Desktop app → Run workflow with *publish*
ticked, or pushing a tag `allive-v<version>`, also publishes.)

Electron is kept on version 37, the last one that runs on macOS 11 Big Sur (the church iMac).

The app's pages come from OpenLP (`/stage/abundant-life/`, `projector.html?claim=1`, `confidence.html`, `mc.html`), so it
always matches the installed plugin. The `?claim=1` projector page asks OpenLP to hand the projector over; OpenLP
only accepts that from the same computer. The end-to-end test (`tests/e2e_live.py`, last phase:
`tests/e2e_desktop.js`) drives the real app against a real OpenLP.
`tests/e2e_desktop_start.js` checks opening the app again while it is still starting, and needs no OpenLP.
