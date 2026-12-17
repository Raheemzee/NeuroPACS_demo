# NeuroMPR PACS: online demo on Render

This folder is the PACS set up as a hosted demo. The client gets a link, signs in with a demo
account, and tries everything in the browser. The software stays on your server, so they can't
take a copy before paying.

**Cost:** Render's 1 CPU / 2 GB plan ($25 a month, billed by the second, so a two-week trial is
about $12) plus a 1 GB disk ($0.25 a month). Render needs a payment card for this plan.

---

## 1. Add your sample cases

Copy your 6 BraTS case folders into `demo_data\`, one folder per study (see
`demo_data\PUT_YOUR_CASES_HERE.txt`). Use research data only, never real patient scans:
this folder goes to GitHub and to the demo server.

If your sample files are `.nii` rather than `.nii.gz`, compress them first (7-Zip → gzip):
GitHub's website rejects files over 25 MB, and compressed BraTS files are 2–10 MB.

## 2. Try it on your PC (optional, 2 minutes)

Double-click `run_demo_locally.bat`, open http://127.0.0.1:5000 and sign in as
`demo-admin` / `ChangeMe-123`. You'll see exactly what the client will see: the demo banner,
your 6 cases, and the features that are switched off. Close the window to stop it.

## 3. Put it in a private GitHub repository

The repository must be **private**: it holds your product's source code.

- **GitHub website:** github.com → New repository → name it (e.g. `neurompr-pacs-demo`) →
  **Private** → Create. Then "uploading an existing file" → drag in **everything inside** this
  folder (including `demo_data`, `static`, `assets`, `render.yaml`, `.python-version`) → Commit.
- **Or GitHub Desktop:** File → Add local repository → choose this folder → create the repository
  → Publish, with "Keep this code private" ticked.

## 4. Create the demo on Render

1. Sign up at render.com (sign in with GitHub is easiest) and add a payment card.
2. **New → Blueprint**, connect your GitHub account, allow access to the private repository, pick it.
3. Render reads `render.yaml` and shows one web service, `neurompr-pacs-demo`
   (Frankfurt, 1 CPU / 2 GB, 1 GB disk). It asks for three values:

   | Setting | What to enter | Example |
   |---|---|---|
   | `NEUROMPR_DEMO_USERS` | Accounts as `username:password:role:Full name`, several separated by `;`. Roles: `admin`, `radiologist`, `viewer`. Passwords 8+ characters, no `:` or `;`. | `client:Str0ng-Pass-26:admin:Client Name; owner:An0ther-Pass-26:admin:Abdulraheem` |
   | `NEUROMPR_DEMO_EXPIRES` | Last day the demo works (`YYYY-MM-DD`). After it, sign-in is refused with your contact details. | `2026-11-10` |
   | `NEUROMPR_DEMO_CONTACT` | Your email, shown on the demo banner. | `you@yourcompany.com` |

4. Click **Apply** (or **Deploy Blueprint**). The first build takes about 3–5 minutes.
   When the log shows `[pacs] ready (online demo)` (it appears after the first visit), open the address at the top of the page,
   e.g. `https://neurompr-pacs-demo.onrender.com`.

Give the client an **admin** account so they can try everything (users, audit log, settings),
and keep a separate account for yourself. The audit log shows what the client did.

### Already created the service with "New → Web Service"?

That works too; you don't have to start again. The Blueprint settings in `render.yaml` aren't
applied that way, so check these in the service's dashboard:

1. **Start command:** leave Render's `gunicorn app:app` (the included `gunicorn.conf.py` sets it up
   correctly) or change it to `python app.py`. Both work.
2. **Settings → Instance Type:** choose the **1 CPU / 2 GB** plan. The 512 MB plans run out of memory
   when studies open in 3D.
3. **Environment:** add `NEUROMPR_DEMO_USERS`, `NEUROMPR_DEMO_EXPIRES` and `NEUROMPR_DEMO_CONTACT`
   (see the table above). On Render, demo mode switches on automatically. If you don't set
   `NEUROMPR_DEMO_USERS`, the log shows a generated sign-in: `sign in as demo-admin / …`.
4. **Disks (optional):** add a 1 GB disk with mount path `/var/data`, so the client's reports and
   measurements survive restarts. It's picked up automatically.

The region can't be changed after creation. Frankfurt is closest to North Africa, so if you picked a
US region and pages feel slow for the client, create a new service (or Blueprint) in Frankfurt.

## 5. Send it to the client

Send the link, their username and their password. Suggest Chrome or Edge on a laptop or desktop
(the 3D view needs WebGL 2). The banner links to an "About this demo" page that lists what's
included, what's switched off, and the data credits.

---

## Managing the demo

All of these are under your service → **Environment** in the Render dashboard. Saving a change
restarts the demo (about 30 seconds).

- **Extend it:** change `NEUROMPR_DEMO_EXPIRES`.
- **Change or add accounts:** edit `NEUROMPR_DEMO_USERS`. The listed accounts are re-created with
  those passwords at every start, and they can't be changed from inside the demo.
- **Start fresh for the next client:** add `NEUROMPR_DEMO_RESET` = `1`, save, wait for it to
  restart, then **delete that variable** and save again. While it's set, every restart wipes
  reports, measurements and added users.
- **Update the software:** upload the changed files to GitHub. Render redeploys automatically.
  For the measurements / annotations / extraction update these are `app.py`, `extraction.py` (new),
  `dicom_io.py`, `static/viewer.html`, `static/demo.html` and `static/pacs.html`. Existing accounts,
  reports and measurements are kept; measurements saved before the axial view was turned (front of
  the head at the top) move with the image.
- **When the trial is over:** Settings → Delete Web Service, so billing stops.

Work the client does (reports, measurements, new users) is kept on the 1 GB disk across
restarts until you reset or delete the service.

## What the demo switches off

These work in the installed version and are switched off online. The client sees a short note
whenever they try one:

- **DICOM networking** (receive from scanners, query/retrieve, send to other PACS): Render only
  carries web traffic, not DICOM's port 11112.
- **Annotations for other PACS** (DICOM presentation states and structured reports).
- **Whole-study export**, **deleting studies**, **adding server folders**, and **changing the demo
  accounts**.
  The viewer's **Extract** window does work online: clients can download features, masks, cropped
  scans, the 3D surface, tables and key images of your sample cases.
- **Uploads** are limited to 200 MB each. The import window tells the client to use only
  anonymised or test files.

## Built-in protection

- Sign-in is required. The first-run "create admin" page is closed.
- After 10 wrong passwords for an account (or 20 from one address), sign-in waits 15 minutes.
- The site asks search engines not to index it, and cookies are sent over HTTPS only.
- Large downloads are compressed: a scan for the 3D view goes from 18 MB to about 2 MB.

## Troubleshooting

| Problem | Check |
|---|---|
| `no such table: users` in the log | The service is running an old copy of `app.py`. Upload the new `app.py` and `gunicorn.conf.py` to GitHub (Render redeploys automatically). |
| Build failed | Open **Logs**. Usually a file is missing from GitHub. Check `static/vendor/niivue-0.57.0.js` and `assets/head_atlas.npz` were uploaded. |
| Worklist is empty | The case folders aren't in `demo_data` on GitHub, or the files aren't BraTS-named (`_flair`, `_t1`, `_t1ce`, `_t2`, or `-t2f`, `-t1n`, `-t1c`, `-t2w`). The log line `dataset roots:` shows where it looked. |
| Can't sign in | The log shows `[demo] accounts: …` or `skipped account …`. Check the `NEUROMPR_DEMO_USERS` format. |
| "This online demo ended" | Change `NEUROMPR_DEMO_EXPIRES`. |
| First 3D view is slow | The first time each study opens in 3D, it downloads about 2 MB per scan and fits the scalp/skull (3–5 s). After that it's cached. |

## All settings

| Variable | Set by | Meaning |
|---|---|---|
| `NEUROMPR_DEMO` | render.yaml | `1` turns on demo mode |
| `NEUROMPR_DEMO_USERS` / `_EXPIRES` / `_CONTACT` | you | accounts, end date, contact |
| `NEUROMPR_DEMO_UPLOAD_MB` | optional | upload limit (default 200) |
| `NEUROMPR_DEMO_RESET` | optional | `1` = wipe the demo's data at start |
| `NEUROMPR_DATA_DIR` | render.yaml | database and reports, on the persistent disk |
| `NEUROMPR_DATASET_ROOTS` | render.yaml | `demo_data` (the sample cases in the repository) |
| `NEUROMPR_HOST`, `PORT` | render.yaml / Render | listen address and port |
| `NEUROMPR_BEHIND_PROXY`, `NEUROMPR_SECURE_COOKIES` | render.yaml | correct client addresses in the audit log; HTTPS-only cookies |
| `PYTHON_VERSION` | render.yaml | 3.13.16, the version it was tested with |
