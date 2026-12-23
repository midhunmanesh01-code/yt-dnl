# StreamVault v2.2

<div align="center">

![Python](https://img.shields.io/badge/Python-3.13-blue?style=for-the-badge&logo=python)
![Flask](https://img.shields.io/badge/Flask-3.1-black?style=for-the-badge&logo=flask)
![JavaScript](https://img.shields.io/badge/JavaScript-ES6-yellow?style=for-the-badge&logo=javascript)
![HTML5](https://img.shields.io/badge/HTML5-E34F26?style=for-the-badge&logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-1572B6?style=for-the-badge&logo=css3&logoColor=white)
![Vercel](https://img.shields.io/badge/Frontend-Vercel-000000?style=for-the-badge)
![Render](https://img.shields.io/badge/Backup-Render-46E3B7?style=for-the-badge)

[Open StreamVault](https://streamvaultapp.vercel.app/)

</div>

---

## 📖 Overview

Choose 480p, 720p, 1080p or MP3 for a public YouTube video you have permission to save.

### What's new in v2.2

- Thumbnails load directly from YouTube as soon as a video ID is recognized. You can see the image and choose a format while title, duration and size estimates are still loading.
- Switching videos cancels outdated requests. Returning to a recent video reuses its details for up to five minutes in the same page.
- Vercel serves the static app. The four-second intro runs independently of Render's wake-up request. The downloader opens in dark mode and the toolbar switches to light mode.
- The browser saves the primary provider's signed attachment directly. Render handles media only when you choose the yt-dlp backup.

### Using StreamVault

1. Paste a single YouTube watch, youtu.be or Shorts link. The **Paste** button reads the clipboard only when clicked. Manual entry works without clipboard access.
2. Check the title and thumbnail. Select **Download** to open the format picker. A preview is optional and you can choose a format while it loads.
3. Choose the quality to start conversion. Keep the tab open and confirm delivery in your browser's download manager.

**Previews and sizes.** As soon as the browser recognizes a valid video ID, it requests the 16:9 thumbnail directly from YouTube. It tries the next rendition if an image fails, takes over 3.5 seconds or returns a tiny placeholder. Changing videos cancels the old preview. A missing image or title never prevents format selection. The yt-dlp-only rollback mode skips previews.

After 160 ms without a change of video, the browser requests [WebDownloader metadata](https://save.brianrianrehan.com/docs) via `POST /api/v1/info`. The provider sees the canonical link and your IP address before conversion. A fast connection or server error can trigger one retry after 400 ms. Timeouts, rate limits and access denials stop the current lookup. The page caches up to 32 successful previews for five minutes in memory, including size estimates. Reloading clears that cache and preserves download history.

The picker labels estimates separately. For MP4 it uses matching combined tracks or adds compatible M4A audio to video-only tracks. Multiple choices give a range. Provider selection, remuxing and availability can change the result. MP3 requires MP3-specific size data, which is usually absent. Source audio size alone cannot predict a transcode. No probe downloads or additional conversions run. Actual sizes come from completed provider byte counts or the prepared backup file, in decimal units.

**History and privacy.** The latest 50 browser handoffs stay in `localStorage` under `streamvault.history.v1`. Each entry contains only the title and thumbnail when available, original YouTube link stripped of tracking and unrelated parameters, requested quality and format, initiation time and actual size when known. Signed URLs, tokens, credentials and files stay out of history. A handoff cannot confirm that a file finished saving. Anyone sharing this browser profile can see the history. Loading history thumbnails may contact YouTube.

Use **Redownload** for a fresh conversion, the trash icon to remove one entry or **Clear all** to remove the list. Saved files are unaffected. If storage is blocked, changes last only in the current tab. Invalid entries are discarded on read.

### Provider flow

The browser sends a canonical YouTube link and format directly to the [WebDownloader public API](https://save.brianrianrehan.com/docs). WebDownloader sees the visitor’s network address, processes the media, and retains it under its own settings. No account key or browser session is requested. Primary media goes straight to the browser. Vercel serves static assets and Render receives at most one anonymous wake request per static page.

- The download manager can show the provider hostname because the browser receives the signed attachment directly. The adapter in `frontend/static/providers.js` starts a single job, polls status every three seconds and shows only reported progress. The page stops waiting after 15 minutes. Keep the tab open.
- A completed job provides a signed URL. The browser downloads directly from WebDownloader. If the browser blocks initiation or the link expires, **Get a fresh download link** requests an updated URL for that job. Once the provider removes the file, start a new conversion.
- On an outage the user can choose the StreamVault backup server. Rate limits and access denials stop the request. Never publish a signed URL or token.
- To switch the Render-hosted page to yt-dlp only, set `STREAMVAULT_PROVIDER=ytdlp` and restart. Unset it to restore the provider.

### Production architecture and deployment

Run `node build-frontend.mjs` from the repository root. Serve `dist/` with a static HTTP server, for example `python -m http.server 8080 --directory dist --bind 127.0.0.1`. This build copies seven files and installs nothing. Flask serves the same `frontend/index.html` and assets directly from the repository with same-origin backup routes, so rollback requires no Node build.

On opening, the static page plays a four-second intro and sends one anonymous `GET /healthz` to Render. Reduced-motion preferences suppress the animation. The request sends no video link, cookies or referrer. Render can see the browser’s IP and origin. Only the explicit backup waits for that request. The backup uses JSON for job creation and status, then a native form POST for the single-use file claim. The static page uses `strict-origin` so the browser can identify the form origin without sharing a page path. Preview and provider requests still suppress referrers.

#### Release procedure

1. Keep the existing Render service at the repository root. Deploy the approved backend revision with `STREAMVAULT_FRONTEND_ORIGIN=https://streamvaultapp.vercel.app` and verify `GET /healthz` returns 204. Leave the value unset to disable cross-origin access. Use one exact origin without a trailing slash. Preview URLs and sibling projects are excluded.
2. Use the Vercel Hobby project `streamvault` with Node 24 and the repository root. No Vercel secrets, functions or environment variables are needed. From a fresh checkout run `vercel link --project streamvault`, `vercel pull --yes --environment=production` and `vercel build --prod`. Confirm `.vercel/output/static/` contains just the HTML and six assets. Publish that build with `vercel deploy --prebuilt --prod` only for the approved release.
3. Verify direct and backup downloads from the assigned HTTPS domain. If the backend moves, update the public `data-backend` origin in `frontend/index.html` and the connect and form destinations in `vercel.json` together. Never put secrets in the frontend.
4. For a frontend regression, promote the previous working Vercel deployment. The Git tag `backup/pre-v2.2` preserves the preceding stable revision. The [Render page](https://streamvault-e2b4.onrender.com/) is a separate fallback. History stays on the origin where it was recorded.

Run `python -m tests.ui_separated` with Node, Playwright and Chrome for two-site testing with delayed startup. It serves the build with the configured headers and uses a temporary loopback backend. For opt-in open-film checks, use `python -m tests.live_preview --static`, `python -m tests.live_provider --static` and `python -m tests.ui_separated --live-backup`. The first two block Render. The third downloads the Sintel trailer through local Flask.

## 🚀 Run the web app

Use Python 3.11 or newer. Install FFmpeg and ffprobe on PATH to merge separate streams. Without these tools, video selection is limited to combined MP4 streams.

From the repository root, run `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` on Windows PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
python -m pip install -r requirements.txt
python backend/app.py
```

Open [StreamVault locally](http://127.0.0.1:5000).

### Render deployments

The [production backend](https://streamvault-e2b4.onrender.com/) runs Flask. Verify the deployed commit in Render after updating `main`. If automatic deployment is disabled, choose **Manual Deploy → Deploy latest commit** on the existing service. Check that the fallback page serves assets from the same revision. The [staging service](https://streamvault-staging.onrender.com/) has a separate reference blueprint.

The configuration uses Python 3.13.13 from `.python-version`, health check `/` and these commands from the repo root. Never configure a profile, credentials or cookie file on Render.

**Build**

```sh
python -m pip install -r requirements.txt && python -m pip check && python -m backend.check_runtime
```

**Start**

```sh
python -m backend.check_runtime && exec gunicorn backend.app:app --bind 0.0.0.0:$PORT --workers 1 --threads 3 --timeout 180
```

Check the **runtime** logs after startup for FFmpeg, ffprobe and `StreamVault runtime OK` with yt-dlp, EJS and Deno versions. A failed check stops startup. Keep a single worker on small instances. Each worker allows one active extraction while serving health checks and completed files. A busy server returns HTTP 503. Public jobs reject live and upcoming streams. The Gunicorn worker timeout does not enforce a per-download time limit.

The server installs `backend/media-requirements.txt`. It pins Deno and uses [yt-dlp's default extras](https://github.com/yt-dlp/yt-dlp/wiki/EJS) for the matching EJS package. The Python API points directly to the installed Deno executable. Update and retest these dependencies together. The downloader uses yt-dlp's own YouTube client selection.

## Backup and troubleshooting

StreamVault stops the public extractor on HTTP 429. Both download routes share a cooldown in the single worker. The server honors a valid upstream `Retry-After` duration or date, or waits 15 minutes when verification or throttling arrives without a usable delay. The cooldown resets on process restart. Expiry never triggers another download automatically. Ordinary file and fragment retries are capped at two and extractor retries are disabled.

## Storage and testing

The backup starts a job with `POST /jobs`, checks its state at `POST /jobs/status` and submits the single-use claim to `POST /jobs/file`. Keep the tab open until the browser starts downloading. Job keys stay in request bodies and page memory. The original synchronous `GET /download` remains available for compatibility.

Use one server process and one instance. Job state is in memory and resets on restart. One extraction can run at a time. At most two completed files may wait for collection. Both routes set a 512 MiB limit per track. The background transfer also checks byte counts and a 15-minute time limit during download progress callbacks. These checks cannot interrupt a stalled extractor or FFmpeg process.

Backup downloads use separate temporary directories under `downloads/` in the server's working directory. `GET /storage` returns aggregate temporary usage. Files are removed after response close, disconnect during transfer or failure. Unclaimed jobs expire five minutes after processing. Forced process termination may leave temporary files.

```sh
python -m unittest discover -v
python -m tests.live_public
```

The first command runs offline tests with generated clips, a loopback server and cookie-free public transfers. FFmpeg and ffprobe are needed for the transfer tests. The second is opt-in and downloads the [Blender Foundation's open movie trailer](https://durian.blender.org/about/) from YouTube at all four settings, then checks the streams with ffprobe and removes test files. It stops on the first failure.

Install Playwright in the test environment with `python -m pip install playwright` and use installed Chrome.

- `python -m tests.ui_smoke` checks all four formats, browser delivery, recovery and fallback with simulated providers.
- `python -m tests.ui_enhancements` checks preview races, input validation, estimates, history, storage failures, redownloads and request destinations offline.
- `python -m tests.ui_preview` exercises out-of-order images, metadata failures, request limits, fallback, cache hits and expiry using local fixtures.
- `python -m tests.live_timing` measures real Chrome previews on desktop and emulated mobile using Big Buck Bunny and the Sintel trailer. The final case repeats the first ID with another URL. Use `--slow` for a throttled mobile run with 350 ms latency and 100 KB/s downstream. Times start at the input event. `imageMs` marks the first frame with nonzero image opacity. `detailsMs` marks metadata success or failure, so check the reported title and network events too.
- `python -m tests.live_preview` checks one real Blender preview without conversion. It saves responsive Chrome screenshots in the ignored `screenshots/` directory. The history layout uses a sample entry.
- For authorized live tests run `python -m tests.live_provider` locally or `python -m tests.live_provider --staging` against the existing deployment. These download Blender’s Big Buck Bunny four times, check automatic browser delivery, stream dimensions, duration, full decode, throughput and application request paths. Use `--formats mp3` for a single case. Use `--production` only for authorized post-deployment checks. Mobile-sized tests use Chrome touch emulation.

---

## ⚠ Known Limitations

- A thumbnail can appear before details or estimates are available. Network latency and the metadata provider determine how long those fields take.
- Some YouTube videos may trigger bot verification.
- Age-restricted or private videos require authentication.
- Very large videos may exceed free hosting limitations.
- Availability depends on YouTube's current restrictions.

---

## Deferred features

- **Integrated YouTube search.** The documented [search.list method](https://developers.google.com/youtube/v3/docs/search/list) is subject to [YouTube API developer policies, section III.E.1](https://developers.google.com/youtube/terms/developer-policies). Download clients require prior written approval from YouTube. No suitable authorized free search API was identified for this workflow. StreamVault uses direct links and requires no search key.
- **Playlists.** Only the selected video is processed.

---

## 🤝 Contributing

Contributions are welcome!

1. Fork the repository
2. Create a new branch

```bash
git checkout -b feature-name
```

3. Commit your changes

```bash
git commit -m "Add feature"
```

4. Push the branch

```bash
git push origin feature-name
```

5. Open a Pull Request

---

## 📜 License

This project is intended for educational and personal learning purposes.

Users are responsible for complying with YouTube's Terms of Service and applicable copyright laws when downloading content.

---

## ⭐ Support

If you found this project useful, consider giving it a ⭐ on GitHub!

---

<div align="center">

**Built with ❤️ using Flask, yt-dlp and Python**

**Made by Midhun Manesh**

</div>
