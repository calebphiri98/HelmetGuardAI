# HelmetGuard AI — Vercel browser entrance

This directory is independent of the existing FastAPI server. Keep Render operational. The public entrance runs the existing 640×640 ONNX model in an isolated browser worker, using WASM CPU inference. It does not use the Neon connection string, Supabase signed URL, checkpoint code, or send camera frames/incident records to the server. The Admin panel link opens the existing Render service at https://helmetguardai.onrender.com/admin, so admin pages can still have cold starts. The existing dashboard, admin login, image/video analysis and database remain on Render. No server API migration is included. Public decisions are advisory; no physical access control.

## Local verification (PowerShell, from HelmetGuard_AI)

```powershell
New-Item -ItemType Directory -Force vercel-entrance/public/models | Out-Null
Copy-Item models/helmet_detector.onnx vercel-entrance/public/models/helmet_detector.onnx -Force
Set-Location vercel-entrance
npm.cmd install
npm.cmd test
npm.cmd run build
py -m http.server 8080 --bind 127.0.0.1 --directory dist
```

Open http://127.0.0.1:8080/ and start the camera. Allow the browser camera permission. Test a helmet, uncovered head, no person, two people, voice completion and the two-second delay, and stop/start. Test a phone after HTTPS deployment. The first model/runtime download can be substantial; low-powered devices can be slow. Real browser inference and parity with Python are not yet verified. The original test metrics apply to the original pipeline, not a new browser benchmark. The worker refuses unexpected model shape and hashes the model. No public check is saved to Neon. Do not use the system as the sole industrial safety decision.

## Before public deployment

The actual ONNX metadata declares AGPL-3.0. The dataset page for version 13 lists Public Domain. Serving ONNX in a browser necessarily gives visitors access to the weights, even when a private bucket is used to deliver them. Review Ultralytics requirements, including corresponding source, training/export code and notices; make the required source available under compatible terms if you have the rights to do so, or obtain applicable permission. The patch does not relicense your existing project. Do not deploy publicly until these requirements are addressed. Never publish .env, database credentials, personal incident data, or notebooks containing credentials. Vercel Hobby is intended for personal, non-commercial use and subject to quotas.

## Deploy to Vercel after license review and successful local tests

From the original repository root, stage the new directory (node_modules/dist/.vercel and .env remain ignored). The existing root .gitignore ignores all ONNX weights. If authorized to distribute, explicitly force-add **only** vercel-entrance/public/models/helmet_detector.onnx. Include the npm-generated package-lock.json. Review staged filenames and source before committing/pushing. Ensure corresponding source and license notices are available as required. Import the existing GitHub repository into a new Vercel project with Root Directory `vercel-entrance`, Framework Preset `Other`, install command `npm install --no-audit --no-fund`, build command `npm run build`, and output directory `dist`. No environment variables. The included vercel.json redirects /entry and /browser to / and /admin and /login to the existing Render service. Check the assigned Vercel URL. Do not change Render APP_ORIGIN or Neon settings.

## Verification performed in preparation

Eight Node tests passed for letterbox preprocessing, CHW conversion, class-aware NMS, conservative checks, audio sequencing, the two-second pause and no frame uploads (simulated browser APIs). The exact ONNX was run using OpenCV DNN; output [1,6,8400] and the JS decoder recognized a helmet in a previous private test image. No test image is included. npm network access and local Chromium navigation were blocked in the preparation environment; actual WASM runtime build, real browser inference, deployment and phone audio must be tested locally. No retraining or evaluation equivalence is claimed.
