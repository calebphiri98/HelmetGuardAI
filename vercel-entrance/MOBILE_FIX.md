# Browser compatibility recovery

This patch replaces only Vercel entrance files. It restores the previous single-threaded WASM initialization (no COOP/COEP headers), removes technical diagnostics from the public interface, and keeps detailed diagnostics in the browser console. The desktop still uses the verified 640 model. The mobile version uses a separate 320 export from the same original checkpoint. The original files and Render/Neon admin system are not changed.

## Local export (one time)
From the repository root in PowerShell:

```powershell
$py = "$env:USERPROFILE\Downloads\HelmetDetection\.venv\Scripts\python.exe"
& $py -m pip install onnx
& $py vercel-entrance/export_mobile.py
```

The export checks the parent checkpoint SHA256, class names, ONNX graph, input shape and CPU forward-pass output shape. No training occurs. It writes `public/models/helmet_detector_320.onnx` and `public/models/mobile-model.json`. The original model is not overwritten. The 320-pixel model has one quarter of the input pixels of the 640 model, but actual speed and accuracy are not established by this ratio. The original test metrics apply to 640, not 320. Evaluate the new resolution before making safety claims. The export must be performed locally; this patch does not contain the new model.

```powershell
cd vercel-entrance
npm.cmd test
npm.cmd run build
py -m http.server 8080 --bind 127.0.0.1 --directory dist
```

Desktop uses 640; mobile browsers identified by mobile user agent use 320. If the mobile model is missing, initialization fails, or two consecutive results exceed the 6s freshness bound, the camera stops and visitors receive a simple retry message. No server inference fallback, upload or redirect is offered. The Admin panel link still opens the existing Render dashboard. Results with uncertain detections cannot grant entry. Both versions keep the audio-completion + two-second cycle. Public camera checks remain advisory, not physical access control.

Commit the export script, manifest and mobile model alongside the changed code after meeting applicable model redistribution/license conditions (see model NOTICE). The build verifies both model fingerprints. If export fails, desktop recovery can still be deployed without the mobile files; mobile visitors cannot complete checks until the mobile model is available. Do not commit `.env`, data, node_modules or dist.

The automated JavaScript tests use synthetic detections and simulated camera/worker/audio events. Real mobile inference speed, real camera/audio behavior and 320 model accuracy require validation on devices. The public entrance remains entirely on Vercel; the separate Render admin dashboard may still sleep.
