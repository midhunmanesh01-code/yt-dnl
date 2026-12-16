# 🎥 StreamVault

<div align="center">

![Python](https://img.shields.io/badge/Python-3.13-blue?style=for-the-badge&logo=python)
![Flask](https://img.shields.io/badge/Flask-3.1-black?style=for-the-badge&logo=flask)
![JavaScript](https://img.shields.io/badge/JavaScript-ES6-yellow?style=for-the-badge&logo=javascript)
![HTML5](https://img.shields.io/badge/HTML5-E34F26?style=for-the-badge&logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-1572B6?style=for-the-badge&logo=css3&logoColor=white)
![Render](https://img.shields.io/badge/Hosted%20on-Render-46E3B7?style=for-the-badge)

*A modern web-based YouTube video downloader built using Flask and yt-dlp.*

</div>

---

## 📖 Overview

StreamVault downloads a single YouTube video or audio track with yt-dlp. Only download media you own or have permission to save.

- Paste a public YouTube link, choose the video quality or audio only, and save the attachment. No software installation or account access is required for visitors.
- For authorized content that requires sign-in, choose **Use my browser session**. The optional [desktop companion](backend/COMPANION.md) runs on your own computer.
- Video choices are maximum heights of 480, 720 or 1080 pixels. StreamVault uses the best available stream under that cap, without upscaling. Widescreen videos may be shorter. The file name includes the selected stream's actual height. Audio keeps its original format, typically M4A or WebM.

### Project demonstration

Choose **Try the Sintel trailer** or open [the staging demo](https://streamvault-staging.onrender.com/?demo=sintel#tool). For this [specific trailer](https://www.youtube.com/watch?v=HOfdboHvshg) the quality dialog identifies the source as the [publisher’s original release](https://durian.blender.org/download/). The app checks the file against a known SHA-256 hash, then remuxes the MP4 or extracts the audio. © Blender Foundation | www.sintel.org, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).

The sample demonstrates background preparation and browser delivery independently of YouTube availability. All other video IDs go to yt-dlp. A successful sample does not establish that YouTube accepts requests from the host.

## 🚀 Run the web app

Use Python 3.11 or newer. Install FFmpeg and ffprobe on PATH to merge separate streams. Without these tools, video selection is limited to combined MP4 streams.

From the repository root, run `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` on Windows PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
python -m pip install -r requirements.txt
python backend/app.py
```

Open [StreamVault locally](http://127.0.0.1:5000).

### Render staging

Create a **new** Render Blueprint from this repository. Choose branch `feature/user-authentication` and Blueprint Path `render.staging.yaml`. Confirm that the preview creates only one new free service named `streamvault-staging` and changes no existing services. Leave the root directory empty. The Blueprint disables automatic service deploys. Free services share workspace usage limits. Suspend staging after testing.

For a manually created Python web service use the same branch, Python 3.13.13 from `.python-version`, health check `/` and these commands from the repo root. Never configure a profile, credentials or cookie file on Render.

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

## Optional local authentication

1. Check **Use my browser session** before choosing quality. The page builds a command from the validated video ID and format in memory. No download job or video link is sent to Flask in this mode, including for the demo ID.
2. Download the companion ZIP, extract it and follow [COMPANION.md](backend/COMPANION.md). The ZIP contains only the two Python modules, runtime check, dependency pins and instructions. From a source checkout you can instead use `python -m backend.companion "https://youtu.be/HOfdboHvshg" 720p` in the project environment.
3. Run the command in your terminal. Choose your own browser and explicit profile folder. Verify the video and profile before typing `YES` for that one download. Press Enter to decline. No profile or consent is remembered. Output stays in your home Downloads folder.

Only the companion requests [yt-dlp browser authentication](https://github.com/yt-dlp/yt-dlp#filesystem-options). It uses a fresh yt-dlp instance for each download. The companion has no listening port, upload or cookie export. yt-dlp may read cookies for all sites in the selected profile and use temporary local files during browser access. Use a dedicated profile with only YouTube signed in. Account use can carry [a risk of restrictions](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies). Never paste credentials or cookies into StreamVault. The web service accepts no profile or authentication parameters.

## Privacy and troubleshooting

An unreadable, expired or signed-out profile stops the local job. Check the selected folder, sign in directly in your browser and confirm playback. Some browser or OS configurations prevent local access. If verification is requested, complete it in your browser and wait. There is no automatic retry of the job, no shared account and no fallback to a hosted download. Use automated retrieval only where the platform and rights holder permit it.

StreamVault stops the public extractor on HTTP 429. Both download routes share a cooldown in the single worker. The server honors a valid upstream `Retry-After` duration or date, or waits 15 minutes when verification or throttling arrives without a usable delay. The cooldown resets on process restart. Expiry never triggers another download automatically. Ordinary file and fragment retries are capped at two and extractor retries are disabled.

## Storage and testing

The page starts a job with `POST /jobs`, checks its state at `POST /jobs/status` and submits the single-use claim to `POST /jobs/file`. Keep the tab open until the browser starts downloading. Job keys stay in request bodies and page memory. The original synchronous `GET /download` remains available for compatibility.

Use one server process and one instance. Job state is in memory and resets on restart. One extraction can run at a time. At most two completed files may wait for collection. The background transfer checks a 512 MiB limit per track and a 15-minute time limit during download progress callbacks. These checks cannot interrupt a stalled extractor or FFmpeg process.

Public downloads use separate temporary directories under `downloads/` in the server's working directory. `GET /storage` returns aggregate temporary usage. Files are removed after response close, disconnect during transfer or failure. Unclaimed jobs expire five minutes after processing. Forced process termination may leave temporary files.

```sh
python -m unittest discover -v
python -m tests.live_public
```

The first command runs offline tests with generated clips, a loopback server and simulated browser access. FFmpeg and ffprobe are needed for the transfer tests. The second is opt-in and downloads the [Blender Foundation's open movie trailer](https://durian.blender.org/about/) from YouTube at all four settings, then checks the streams with ffprobe and removes test files. It stops on the first failure.

Run `python -m tests.browser_transfer` with Firefox installed to test yt-dlp's actual browser reader. A disposable Firefox profile receives a synthetic session from a loopback server. The test checks all four protected transfers with ffprobe and verifies that a second profile cannot reuse the session. This replaces the YouTube extractor with a test source and never uses a YouTube account.

For optional UI tests, install Playwright in the test environment with `python -m pip install playwright` and run `python -m tests.ui_smoke` with Chrome installed. The test uses a temporary browser profile and simulated clipboard. It checks both modes at mobile and desktop sizes.

---

## ⚠ Known Limitations

- Some YouTube videos may trigger bot verification.
- Age-restricted or private videos require authentication.
- Very large videos may exceed free hosting limitations.
- Availability depends on YouTube's current restrictions.

---

## 🔮 Future Improvements

- Thumbnail preview
- Video title preview
- File size estimation
- Download progress indicator
- Playlist support
- Search functionality
- Download history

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
