# Mobile browser inference update

Apply over the existing project root. This changes only `vercel-entrance`, not the Render backend, Neon database, admin account, or model.

- The original confirmation window reset after 3 seconds between captured frames. It now tolerates up to 8 seconds, with an overall helmet confirmation window of 15 seconds. Three consistent helmet observations are still required.
- Individual results older than 6 seconds are still rejected; slow devices get a visible explanation. No threshold or model weights changed.
- The Vercel response headers enable cross-origin isolation. On supported devices with at least four reported logical processors, the worker requests two CPU threads. On initialization failure it retries once in a fresh single-thread worker. Local Python HTTP serving without isolation still uses one thread.
- The page reports model download, verification, initialization and last frame latency; unclear framing and missing detections are distinguished. The audio logic and two-second pause remain unchanged.

Run `npm.cmd test` and `npm.cmd run build` in `vercel-entrance`. Test on the deployed HTTPS website in a regular updated phone browser, not an embedded social-media browser. The local tests simulate slow frames and audio; physical phone testing and real multi-thread WASM performance remain unverified. If every frame takes six seconds or longer, the application will not approve entry; use the existing server-side Render version as a fallback or evaluate a smaller browser inference export separately.
