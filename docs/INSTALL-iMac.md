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
| `Closing` | Optional. Images for a looping closing slide | Closing loop |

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

## If something goes wrong

- **The Sunday Prep menu isn't there:** check step 4's path exactly, then Settings → Manage Plugins.
- **"plugin is switched off":** Settings → Manage Plugins, make Images and Presentations Active.
- **Sermon PDF won't load:** drag the PDF into the service by hand as usual. Check Settings → Presentations has
  PDF enabled.
- **Turn it off completely:** Settings → Manage Plugins → Sunday Prep → Inactive. Your services keep working;
  items it already created are ordinary OpenLP image/presentation items.
- **Remove it:** quit OpenLP and delete the `sunday_prep` folder from step 4.
