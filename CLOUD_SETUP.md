# HelmetGuard AI — browser camera and cloud deployment

## Update a working installation (Windows)

Stop the server. Back up the project and local data. Extract the update ZIP into Downloads and replace matching files inside HelmetGuard_AI. It does not contain your `.env`, data, model weights, or README; your Neon account and local model files are unchanged. Keep your existing `.env` with `HELMETGUARD_DB=postgres` and `DATABASE_URL`. No new package is required in an already working Neon environment.

Run `start.cmd` as before. Open `http://127.0.0.1:8765/` for the existing DirectShow entrance, or `http://127.0.0.1:8765/browser` for the new browser-camera checkpoint. Stop the old camera before starting the browser camera. Allow camera access and tick the processing notice, then click Start check. Test a hard hat, bare head, intermittent detections, and clearing the frame. Log in to the admin dashboard and verify Neon incident evidence. Two separate browser sessions have independent decision history; they share one CPU inference slot, so the second may briefly show busy. A phone cannot access your PC's loopback address. HTTPS hosting is required for ordinary remote browser access.

## Hosting configuration (Render Docker or an equivalent HTTPS host)

Do not expose the old Windows launcher to the network. Use the supplied Dockerfile and `cloud_start.py` with a single process/instance. The service uses the existing Neon database and existing administrator; if using a different database, create the administrator locally against that database using `admin_auth.py setup` before deployment. Do not place a password in a build command.

1. Push the source updates (including Dockerfile, .dockerignore and CLOUD_SETUP.md). Verify `.env`, `data/` and trained weights are excluded from Git. Do not commit credentials or test evidence.
2. In Render, create a Web Service from the GitHub repository, choose Docker, and choose a CPU service with enough memory to load PyTorch and run the model (start with at least 2 GB and measure; no assurance that a free tier will work). Disable automatic deploy until configuration is complete. Use one instance, not multiple workers or replicas. Set health check path `/health`. Render provides the port via `PORT`; the launcher binds to `0.0.0.0`.
3. In the service's private environment settings, set:

| Name | Value |
|---|---|
| APP_ENV | production |
| APP_ORIGIN | Exact public HTTPS origin, e.g. `https://your-service.onrender.com` (use your assigned hostname, no trailing path) |
| HELMETGUARD_DB | postgres |
| DATABASE_URL | Your existing private Neon URI |
| HELMETGUARD_PUBLIC_INCIDENTS | Optional; default false. Set true only for a controlled, consented checkpoint where incident logging is appropriate. |
| HELMETGUARD_MODEL_URL | Private HTTPS download URL for the original `helmet_detector.pt`, if not supplied as a local server file |
| HELMETGUARD_MODEL | Optional absolute path to a verified model file, or a writable path where the download is saved |

The trained file is intentionally absent from Git. Before distribution, verify the dataset and model licensing. Provision a private HTTPS artifact URL (e.g. a signed object-storage URL) or mount the exact original file on the hosting server. Do not post the URL if it grants access to private assets. It must remain valid for every cold start that lacks the cached file. The launcher limits the download to 20 MiB and checks the original SHA256 before loading. It fails closed if the file or hash is wrong. A persistent disk can keep a privately supplied model and temporary outputs; Neon keeps account and incident data. No ONNX model is required for this PyTorch deployment.

4. Deploy only once all values are present. Check the build logs for dependency installation, model provisioning, schema checks, and successful Uvicorn startup. The prior Docker build and deployment worked on the user’s Render service; this update needs redeployment and live host testing. A Linux-specific dependency compatibility adjustment may be needed. HTTPS terminates at the hosting provider; the app enforces the configured origin, secure cookies and trusted Host header, and does not trust arbitrary forwarded headers.
5. Open your actual HTTPS site on the PC and phone. Accept the camera-processing notice and allow camera access. Use the admin login separately. Test allowed, denied, stale/slow network, stop, independent sessions, logout, evidence retrieval and server restart. Verify the database still contains the incidents. Test these before sharing the public website. Configure additional abuse controls and monitor CPU and storage if usage grows.

## Design and limits

- Existing local mode is preserved; no change to the original model or its evaluated 640/0.40/0.45 entrance settings. The browser sends sampled JPEG frames (up to 640 pixels on longest edge) and receives compact detection coordinates and advisory decisions. The live preview remains on the device during slow inference. Network/camera performance affects results; no guarantee of live FPS or original evaluation metrics on new field footage.
- Each browser receives a random short-lived token in memory, with 90-second idle expiry and 4-session capacity. Frame requests are serialized per session, bounded at 512 KiB, limited in size/format, and inference is globally serialized. Stale or ambiguous results do not grant entry. No checkpoint code is required. Active camera sessions have no fixed duration limit; inactivity for more than 90 seconds expires the session. Public start limits and one inference slot remain; these are shared limits, not a complete abuse-prevention system. Session state is in memory and resets on restart. The existing administrator login lockout is shared across users; additional abuse protection is advisable for public use.
- Public production browser checks do not store incidents or JPEG evidence by default. Local mode and administrator uploads keep their existing logging behavior. Enabling HELMETGUARD_PUBLIC_INCIDENTS=true explicitly permits public browser incident logging subject to the application setting and consent; use only for a controlled deployment. Existing records are untouched. Browser frames are transmitted to the server; do not use this with unauthorized footage. Other annotated outputs/videos are temporary files on the server and can disappear at redeployment. Production admin live-monitoring links to the browser checkpoint rather than providing a central multi-camera surveillance feed. Image/video analysis and incident review remain admin-only. Add explicit retention, quotas, independent security review and stronger traffic controls before real-world deployment.
- It is an advisory prototype, not physical access control. A held helmet may be misclassified as worn; staff must confirm. No field certification. No public hosting was performed as part of this update.

## Tests

`python -m unittest discover -s tests` (requires development-only httpx and the original model file for existing hash check); `node tests/test_entry_audio.cjs`; `node tests/test_entry_audio.cjs browser-entry.js`; `node tests/test_browser_preview.cjs`. Tests use temporary SQLite and mock detections for browser workflows, not real camera hardware or live Neon. The existing Neon connection was verified by the user before this update. Check the Windows/phone workflows again after upgrading.

## Public entrance and continuous camera checks

Remove HELMETGUARD_CHECKPOINT_CODE from Render after deploying this version; the variable is no longer read. Visitors only need to agree to camera processing and start the camera. No Neon or model configuration changes are necessary. The browser displays the local video element rather than switching JPEG images returned by the server. Inference samples travel separately, one at a time. Slow, busy or failed requests retain the video and retry with bounded backoff. Detection boxes are drawn only for recent responses and may be briefly hidden when responses are delayed. The on-screen status reports the latest response time. Browser-only decision windows tolerate slower sampling; approval still requires three consecutive unambiguous helmet detections, and the UI refuses to display/speak approval for a sample six seconds old or more. Denial feedback tolerates intermittent misses; its voice can finish through ordinary state changes. Active camera checks continue without a fixed two-minute cutoff. Inactive sessions expire after 90 seconds; explicit stop frees the session immediately. Page hiding, explicit stop, session expiration or camera disconnection intentionally stop camera capture. This is not a guarantee of inference speed: measure the response time and upgrade the server if consistently delayed. Public entrance checks default to no stored incident images or records; admin uploads and local mode continue to log as configured.
