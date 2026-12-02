# HelmetGuard AI — Entrance + Protected Management + Neon PostgreSQL

Local industrial helmet detection and incident-review web application. Built around your previously trained YOLOv8n model; no training or API keys needed.

## Database setup (Neon or offline SQLite)

To use Neon, copy `.env.example` to `.env`, open `.env` locally and paste your full connection URI after `DATABASE_URL=`. Use the connection string provided by Neon, including `sslmode=require` (or a stronger verifying TLS mode). Keep `HELMETGUARD_DB=postgres`. Never commit or share `.env`. The process environment takes precedence over `.env`.

Run `start.cmd`. It installs missing web dependencies, checks the database, creates tables if absent and prompts for the first administrator if needed. The new Neon database starts empty; the previous SQLite administrator and incident history are NOT migrated. Create your own administrator in the terminal. PostgreSQL mode saves hashed administrator credentials, sessions, login limits, incident records, settings, and private JPEG evidence (longest side at most 1280 pixels) in Neon. Annotated downloads and temporary video files remain local. Use authorized footage only, and monitor your database storage usage. Existing local data is not overwritten.

To use your previous offline records, stop the server, change `HELMETGUARD_DB=sqlite` in `.env`, and restart. The SQLite database, local JPEG evidence and settings JSON remain separate. There is no automatic sync or fallback; PostgreSQL errors fail rather than silently writing to SQLite. Neon mode requires a working internet connection; the inference itself still runs locally. `reset-admin.cmd` resets the administrator in the selected database. The `check_database.py` script creates missing tables and prints only table counts, never the connection URI. All automated application tests use temporary SQLite databases; the PostgreSQL SQL/adapter contract tests do not require your credentials. Live Neon verification requires your own database and is not covered by those tests.

This upgrade changes storage, not hosting: the app still binds to localhost and uses the computer's webcam. Browser camera support, HTTPS, public-hosting configuration and security review are still needed before public deployment.

## Run on your Windows PC

1. Keep the original `Downloads\HelmetDetection` folder (including `.venv`) and close its running webcam demo with Q. Extract this ZIP into Downloads. Open the extracted `HelmetGuard_AI` folder.
2. Double-click `start.cmd`. Alternatively open PowerShell in the folder and run `powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1`.
3. The launcher reuses your existing Python environment at `%USERPROFILE%\Downloads\HelmetDetection\.venv` if found, otherwise uses a project-local `.venv`. A fresh environment requires installing the full Python requirements. The existing environment needs only the web packages if missing; internet is needed once for that installation. It does not automatically replace working AI packages.
4. When the terminal reports Uvicorn is running, open **http://127.0.0.1:8765/** for the entrance screen or **http://127.0.0.1:8765/admin** for the original management dashboard. Keep the terminal open. The launcher prompts for your first administrator account if none exists. No API keys required.
5. On the entrance screen click **Start check** once to enable the camera and browser audio. Stand alone in the centre, with your head clearly visible. Wait for a stable detection. Step out of the camera view between people. Use Stop camera before another analysis or settings change. Ctrl+C in the server terminal shuts down the application.

## Upgrade from the original web project

Stop the old server (Ctrl+C), and back up its entire project folder, particularly `data/` if you have incident history. Extract the new ZIP into a separate location first. You can copy the old `data/` folder into the new project with both servers stopped, or merge the new project files into the old folder without deleting `data/`. Preserve your existing Python virtual environment. Do not run both servers on port 8765 at the same time. Start the new version with `start.cmd`.

## Administrator account and sign-in

- First launch: choose a username (3–32 letters, digits, underscores, hyphens or dots) and password (15–128 characters) in the terminal. Password entry is hidden. Confirm the password; no default credentials or public sign-up exist. The setup command is skipped on subsequent launches if the account exists.
- Open `http://127.0.0.1:8765/admin` and sign in. Direct requests to management APIs, evidence, reports and settings are blocked unless authenticated. Access to the entrance camera operations and its live feed is deliberately public on loopback.
- In SQLite mode the existing `data/helmetguard.sqlite3` database gains `admin_users`, `admin_sessions` and `admin_login_limit` tables; existing incidents are retained. Passwords use salted PBKDF2-HMAC-SHA256 (600,000 rounds). Random session tokens are stored as SHA-256 hashes; browser cookies are HttpOnly and SameSite=Strict. Sessions expire after eight hours. Five unsuccessful attempts within a rolling five-minute window temporarily lock local sign-in for five minutes. No web password reset or public account registration is used. Neon mode stores the same hashes and sessions in PostgreSQL.
- Use **Sign out** before giving workers access to the same browser. The dashboard link **Sign out & entrance** also ends the session. A worker using an already authenticated browser could access the dashboard until sign-out or expiry, so keep admin sessions private. For a shared kiosk, use separate Windows/browser profiles and restrict direct filesystem and terminal access. App authentication cannot protect files from someone who controls the Windows account or can edit the database.
- To reset a forgotten password, stop the server and run `reset-admin.cmd` in the project folder from a trusted Windows account. Enter the existing username and a new private password twice. Existing sessions are revoked and the lockout is cleared. Then start the application normally. No data deletion is needed.
- This version creates one local administrator; account provisioning and multiple administrator management are not implemented. Preserve `data/` and keep database backups private. The server stays at `127.0.0.1:8765`; secure cookies over HTTPS and further security review are required before remote deployment.

## Entrance screen and voice

- `/` and `/entry` open the simplified entrance station; `/admin` opens the existing management dashboard. The entrance is public; the dashboard and management APIs require administrator authentication. The existing monitor and entrance screen share one camera/inference task; stop one before starting another.
- The entrance uses the previously evaluated settings (640 pixels, confidence 0.40, NMS IoU 0.45), irrespective of dashboard image-size and threshold changes. Camera index, CPU threads and incident logging settings are shared. 
- Entry approval requires three consecutive centered helmet detections over at least one second. A warning requires two distinct centered bare-head detections over at least 0.25 seconds within three seconds; short missed frames no longer erase bare-head evidence. A confirmed denial remains visible for up to four seconds after recent confirming evidence, unless a new stable helmet result replaces it. Uncertain, mixed, small, off-centre and stale detections never produce a new approval. These are heuristics, not proof of wearing.
- A decision is announced once until the opposite result is confirmed or the camera has fresh no-detection frames for at least 2.5 seconds and any denial hold has expired. Warnings play to completion during ordinary detection changes. An approval voice is cancelled when approval is withdrawn; explicit Stop, Sound off, navigation or a new camera session cancels playback. If a warning is playing, a new approval voice can play afterward only if approval remains fresh. Included local WAV clips need a user click to enable sound. No speech API is needed.
- A stable denial creates one pending incident with source `entry` when incident logging is enabled. The dashboard displays and reviews this evidence with the existing workflow. An approval does not store a photograph or create an incident. This is not an attendance log or count of unique entrants.
- The model detects helmet and head objects, not identities or person-to-helmet associations. A helmet held in front of the camera or a missed head can cause a false approval. Require a supervisor to verify each entry; no door or gate is connected. Real-world entrance accuracy, audio playback and Windows webcam integration need local testing. Do not rely on this for actual industrial access enforcement.


Manual startup with your existing environment:

```powershell
cd "$env:USERPROFILE\Downloads\HelmetGuard_AI"
$py = "$env:USERPROFILE\Downloads\HelmetDetection\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-web.txt
& $py admin_auth.py setup
& $py -m uvicorn app:app --host 127.0.0.1 --port 8765
```

The supplied launcher is preferable. If the ZIP extraction location differs, adjust the `cd` command. For a fresh setup use `py -m venv .venv`, then `\.venv\Scripts\python.exe` with the current-directory prefix (`.\.venv\Scripts\python.exe -m pip install -r requirements-full.txt`). Windows N requires Media Feature Pack, and the Visual C++ runtime may be required. Your existing working environment already addresses these issues.

## Modules

- Overview: actual stored incident counts and seven UTC-day activity chart (empty until events are recorded).
- Live monitoring: annotated local camera feed, processing FPS and inference latency, head/helmet counts and potential violation notices. DirectShow is prioritized on Windows, as it fixed your camera issue. The launcher disables MSMF. Stop the prior OpenCV demo before starting this application.
- Image analysis: local JPG/PNG/BMP/WebP, annotated result download, max 15 MiB and 24 megapixels.
- Video analysis: upload up to 100 MiB, max 3000 source frames per job, optional frame sampling, progress, cancellation, annotated MP4 download (no audio). Some codecs require conversion to a supported format. Browser previews are still frames; output MP4 may need a local player.
- Incident history: selected database, private JPEG evidence (local in SQLite mode, PostgreSQL in Neon mode), review pending/confirmed/dismissed, reviewer notes, deletion, CSV export.
- Model performance: recorded validation/test metrics, model provenance and original settings.
- Settings: threshold, image size, camera index, CPU threads, logging and cooldown. Defaults: 0.40 confidence, 0.45 NMS IoU, 640 pixels, 2 CPU threads.

## Model and evidence

`models/helmet_detector.pt` is the exact uploaded trained model. SHA256 `eb0bafac892bbe26385e57e8e006a82d95be7cb138b32230a6621863f3f73033` is checked before inference. `models/helmet_detector.onnx` is the original exported ONNX file, included for future benchmarking; this web version uses PyTorch CPU, not ONNX. Original model configuration, test report, export and benchmark JSON are included. No external AI or Roboflow API is called. The app loads weights lazily on first analysis. The first prediction may be slower.

The model detects two object classes (`head`, `helmet`). It does not track unique workers, establish that every helmet is correctly worn, or certify compliance. A potential incident is recorded when at least one head is detected, with a configurable cooldown for camera/video; a reviewer must confirm it. A missed detection is possible. The test split was historically accessed, and independent workplace testing is outstanding. Reported 96.85% mAP@50 is not per-person accuracy. The 11.41 ms GPU benchmark is not this PC's latency. Smaller image sizes can reduce accuracy. The application is a decision-support prototype, not a safety-certified system.

## Storage and security

Server is bound to loopback; no public hosting or LAN/mobile access is configured. The UI is responsive but phones cannot access your computer's localhost. Administrator login is required for all management APIs and the dashboard. The entrance remains public. Do not expose this HTTP loopback prototype to other devices without HTTPS, additional deployment hardening and privacy review. Use authorized footage only. In SQLite mode, data is stored under `data/`: database, evidence, annotated outputs and configuration. In Neon mode, records and incident evidence are in PostgreSQL; annotated outputs and uploads remain under `data/`. Uploaded video originals are removed after processing. Incident deletion removes its evidence but not other annotated outputs. To remove all outputs, stop the server before deleting `data/outputs`. Back up the data directory with the server stopped if needed. Closing the browser does not stop camera processing; use Stop camera or stop the server. Only one inference task can run at once. No sample incident records are preloaded.

## Troubleshooting

- OpenCV DLL error: verify Windows Media Feature Pack and Visual C++ runtime. Do not downgrade your working environment unnecessarily.
- Camera unavailable: close Camera/Teams/the original demo, verify desktop camera permission, try camera index 1, restart the server if needed.
- Slow inference: start at 640, record FPS and latency, then compare 416 or 320 in Settings. Restore 640 for the evaluated input size. Smaller resolutions have not been separately validated.
- Port in use: stop the earlier server using Ctrl+C. Default port is 8765.
- Missing web dependencies: run the manual pip command above. No Node.js or frontend build required.

## Source structure

`app.py` FastAPI backend and detector; `database.py` database selection and connections; `check_database.py` connection and schema check; `admin_auth.py` administrator credentials and sessions; `reset-admin.cmd` local password reset; `entry_check.py` entrance confirmation logic; `static/` browser UI (HTML/CSS/JS); `models/` frozen model and metrics (weights are excluded from Git; supply the verified deployment weights separately); `tests/` local API smoke tests using a mock detector; `start.cmd` and `start.ps1` Windows launchers. Tests can run with `python -m pip install httpx` then `python -m unittest discover -s tests` (development only). Actual camera/CPU inference needs to be tested on your PC.

Before publishing the trained weights or software publicly, check the dataset and Ultralytics license obligations. The supplied package is for your local project development.
