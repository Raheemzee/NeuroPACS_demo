# NeuroMPR PACS

A small, complete PACS for BraTS-format brain-tumour MRI (and plain DICOM) built around the
NeuroMPR viewer. Flask + plain HTML/JS, SQLite, runs on a CPU-only Windows PC.

## Run

```
pip install -r requirements.txt
python app.py
```

The worklist opens at http://127.0.0.1:5000. On the first visit you create the admin account.

## Configure (top of `app.py`)

| Setting | What it does |
|---|---|
| `DATASET_ROOTS` | Folders scanned for BraTS case folders (indexed in place, never modified). More can be added in **Admin → Datasets**. |
| `DATA_DIR` | Where the database, imported studies, caches and reports live (`pacs_data/`). |
| `REQUIRE_LOGIN` | `False` = single user, no sign-in screen. |
| `HOST` | `"0.0.0.0"` to let other PCs on your network use it. |
| `DICOM_AE_TITLE`, `DICOM_PORT` | This PACS on the DICOM network (default `NEUROMPR`, port `11112`). Windows may ask to allow it through the firewall. |
| `CASE_CACHE_MAX` | Studies kept in RAM (~150 MB each for BraTS). |

## What's in it

- **Archive & worklist**: patients, studies and series in SQLite. BraTS 2021 (`_flair/_t1/_t1ce/_t2/_seg`) and 2023+ (`-t2f/-t1n/-t1c/-t2w/-seg`, ET label 3) naming is recognised, and timepoints of one patient are grouped as priors. You can search, filter and sort, and track reading status, priority, assignment and flags. Thumbnails are generated on demand.
- **Viewer**: NeuroMPR (MPR, measurements, segmentation, 3D) opens per study, with previous/next study navigation (`[` `]`). Measurements and auto/model segmentations are saved to the archive.
  - **Fullscreen for every view**: each of the axial, sagittal and coronal views has a ⛶ button (or press `F` on the active view; `Esc` exits). In fullscreen the slice is rendered sharper (up to 1024 px) and a tool strip gives every tool, undo, hide, series, fit and a PNG of the view. The 3D view keeps its own fullscreen (`Shift+F`).
  - **Measurements** (tool palette on the left): length `L`, length along a path `Y`, bidirectional `B` (longest diameter, then its perpendicular), ratio of two lengths `J` (e.g. the Evans index), angle `A`, Cobb angle `K`, midline shift / deviation `D`, circle / ellipse / rectangle / polygon ROI `Q` `E` `R` `G` (area, mean, SD, min, max), probe `X`. Drag, or click point by point; hold `Shift` to keep lines straight and shapes regular. Paths and polygons can also be traced by holding the button. **Auto-measure** takes the longest axial diameter and its perpendicular from the segmentation.
  - **Annotations**: arrow with a note `1`, text `2`, freehand pen `3`, numbered pin `4`, in six colors, four text sizes and three line widths.
  - **Editing**: Select `V` moves and reshapes; labels can be dragged anywhere and stay tied to their shape by a dotted line; double-click edits the label. Right-click opens a menu (label, hide values, add / remove points, copy to the next or previous slice, color, delete). `Ctrl+C` / `Ctrl+V` copy and paste, `Del` deletes, `Ctrl+Z` / `Ctrl+Y` undo and redo, `H` hides everything, `?` lists all shortcuts. Items are listed on the right with their author, saved with the study, merged when two people work on it at once, and added to the report with a key image of each annotated slice.
  - **In the 3D view**: length, curve, angle, arrow, text and pin (the tools marked 3D) also work in 3D: click the points on the brain or the tumor; dragging still turns the view. Values are true 3D distances and angles in mm and degrees, accurate to about one voxel. A curve is the sum of the straight lines between its points. Clicks land on the tumor where one is visible, otherwise on the brain's surface (*3D tools → Clicks hit* changes that); with the cut-away or crop on they land on the cut face, so points inside the brain can be reached. The fitted scalp and skull are never measured. Items fade while they are on the far side, `V` moves a point along the surface, and clicking an item in the list turns the view to it. Everything drawn on the slices appears in 3D at its true position; **2D marks** switches that off, and with Select a click on one opens its slice. 3D items are in the list, the report, the 3D PNG, panorama and 360° clip, and in the CSV / JSON (plane `3D`, points in mm).
  - **On every 2D view**: the front of the head is at the top of the axial view; patient direction letters (from the file's own orientation), scale bar, and the value and voxel under the pointer (`I` turns them off); magnifier `N`; the right button zooms and the middle button pans with any tool.
  - **Extract** (`Shift+E`): the whole tumor, one of its regions, or an ROI you drew (optionally over neighbouring slices). It gives 16 shape features plus 60 per series (19 first-order; 41 texture: GLCM, GLRLM, GLSZM), the mask and cropped scans as NIfTI, a 3D surface as STL, measurements and annotations as CSV / JSON, and key images as PNG: one by one or as a zip, optionally anonymised.
  - **Tumor on/off per view**: each 2D view has its own **Tumor** button (or `M` on the active view). **OVLY** in the toolbar switches all three at once.
- **Reports**: draft → signed preliminary → signed final (locked) → addenda. Every version is kept.
- **Users & audit**: admin / radiologist / viewer roles. Every sign-in, open, report, export and DICOM transfer is logged.
- **DICOM**: import of files or zips, export (zip, optionally anonymised), and Storage SCP (receive). It answers C-ECHO, C-FIND, C-GET and C-MOVE, and can send to other nodes (C-STORE SCU).
- **Annotations for other PACS** (installed version): DICOM export, anonymised export, sending and query/retrieve include what you drew, in two standard forms. A **Presentation State** (GSPS) draws the shapes, notes and window on the images in viewers that support it; a **Structured Report** (TID 1500) holds every measurement as numbers with units. Items drawn in the 3D view go into a separate 3D Structured Report (Comprehensive 3D SR) with their points in patient coordinates; fewer systems read that type. Annotations on reformatted slices come with that slice as an extra image. If the other system doesn't take one of these objects, everything else is still sent and the message says what was left out. Labels you typed are exported as written, also when anonymised. NeuroMPR doesn't read annotations made in other systems.
- **3D scalp & skull**: BraTS images are skull-stripped, so the head layers come from `assets/head_atlas.npz`. That is real CT head anatomy (an average of many scans) fitted to each patient's brain in about 3 s and cached. Each layer has an on/off toggle and an opacity slider, with Opaque / Glass / Skull-only presets, and the cut-away and crop tools cut them too. **It is not the patient's own anatomy** and is labelled as atlas-fitted in the viewer and reports.
- **CPU performance**: the 3D quality setting (Auto / High / Balanced / Fast) times a frame on your PC. Fast uses a half-resolution 3D volume, and resolution drops while you rotate. niivue is bundled locally, so no internet connection is needed.

Research prototype — not for clinical use.

## Online demo

The same code runs as a hosted online demo (Render) when started with `NEUROMPR_DEMO=1`: ready-made demo accounts with an end date, a demo banner, and DICOM networking, whole-study export, DICOM annotations, deleting and server folders turned off. See **DEMO_GUIDE.md** in the demo package.

`pip install waitress` (in `requirements.txt`) makes `app.py` use the Waitress web server; without it Flask's own server is used.

## Files

`app.py` (server), `extraction.py` (ROI statistics, features, surface, tables), `headmodel.py` (atlas fitting), `dicom_io.py` (DICOM), `dicom_annotations.py` (annotations as DICOM objects; installed package only), `static/` (worklist, viewer, sign-in, bundled niivue),
`assets/` (head atlas + licence), `tools/build_head_atlas.py` (only needed to rebuild the atlas),
`tools/check_features.py` (checks the features against the published IBSI reference values; `tools/` is in the installed package only).
