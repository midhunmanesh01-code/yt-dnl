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

- **Public mode** runs on Flask and sends the result as a browser attachment. No sign-in is required.
- **Use my browser session** prepares a command in the tab. The optional companion runs on the user's desktop and downloads directly from YouTube. The website receives neither the video selection in this mode nor browser session data.
- Video choices are maximum heights of 480, 720 or 1080 pixels. StreamVault uses the best available stream under that cap, without upscaling. Widescreen videos may be shorter. The file name includes the selected stream's actual height. Audio keeps its original format, typically M4A or WebM.

## 🚀 Run the web app

Use Python 3.11 or newer. Install FFmpeg and ffprobe on PATH to merge separate streams. Without these tools, video selection is limited to combined MP4 streams.

From the repository root, run `python -m venv .venv`. Activate it with `.venv\Scripts\Activate.ps1` on Windows PowerShell or `source .venv/bin/activate` on macOS and Linux.

```sh
python -m pip install -r requirements.txt
python backend/app.py
```

Open [StreamVault locally](http://127.0.0.1:5000). Leave the session checkbox clear for public downloads.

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

Both modes install `backend/media-requirements.txt`. It pins Deno and uses [yt-dlp's default extras](https://github.com/yt-dlp/yt-dlp/wiki/EJS) for the matching EJS package. The Python API points directly to the installed Deno executable. Update and retest these dependencies together. The downloader uses yt-dlp's own YouTube client selection.

## Optional desktop companion

1. Paste a video link and choose **Use my browser session**. Choose a quality. The command includes only a validated YouTube ID and quality.
2. Open **First time? Set up the companion**, download the ZIP from a trusted StreamVault deployment and extract it. It contains `companion.py`, `media.py` and `media-requirements.txt`. You can also run the same files from the repository's `backend` directory.
3. Install Python and FFmpeg as above. Open a terminal in the extracted folder, create and activate a virtual environment, then run `python -m pip install -r media-requirements.txt` once.
4. Run the displayed command in that terminal. For example, for the Blender Foundation's [Sintel trailer](https://www.youtube.com/watch?v=HOfdboHvshg), run `python companion.py "https://youtu.be/HOfdboHvshg" 720p`.
5. Choose your own browser and enter the **folder name** of your dedicated YouTube profile. Use the last component of the root directory in Firefox's `about:profiles` or the profile path in Chromium's version page. Firefox uses the default, non-container session. Chrome, Chromium, Brave and Edge support depends on OS and browser protections.
6. Review the selection and type `YES` for this download only. Any other answer cancels before browser access. Find the completed file in your home directory's `Downloads` folder. Duplicate titles get a numeric suffix.

### Privacy and troubleshooting

- The companion calls yt-dlp's documented [browser authentication option](https://github.com/yt-dlp/yt-dlp#filesystem-options) locally. yt-dlp may read cookies for all sites in the chosen profile and use temporary local copies. Use a dedicated profile with only your own YouTube account. Session data goes to the relevant service during authentication. StreamVault does not export cookies, save them to a database, log them or upload them to Render.
- Use a private OS account. Never use a shared profile, a developer account or anyone else's session. Do not paste credentials or cookie data into StreamVault. The companion runs one job and exits. It starts no listening service.
- If the session is missing or expired, reopen the selected profile and sign in on YouTube. For locked profiles, close the browser and try again or use a dedicated Firefox profile. Browser restrictions may prevent access. There is no fallback to another profile.
- For verification or rate limits, stop, check YouTube directly and wait before retrying. Signed-in downloads may result in account restrictions. StreamVault disables extractor retries and limits ordinary file and fragment retries to two.
- For unavailable formats, check playback, FFmpeg and stream availability. Private videos still require permission. Local mode cannot guarantee access.

## Storage and testing

Public downloads use separate temporary directories under `downloads/` in the server's working directory. `GET /storage` returns aggregate temporary usage. Files are removed after response close, disconnect or failure. Local jobs use a temporary directory inside Downloads and retain only the completed file. Forced process termination may leave temporary files.

```sh
python -m unittest discover -v
python -m tests.live_public
```

The first command runs offline tests with generated clips, a loopback server and simulated browser access. FFmpeg and ffprobe are needed for the transfer tests. The second is opt-in and downloads the [Blender Foundation's open movie trailer](https://durian.blender.org/about/) from YouTube at all four settings, then checks the streams with ffprobe and removes test files. It stops on the first failure.

For optional browser tests, install Playwright in the test environment with `python -m pip install playwright` and run `python -m tests.ui_smoke` with Chrome installed. The test uses a temporary browser profile.

For a real signed-in acceptance test, use an authorized upload restricted to your own test account on your device. Confirm public mode is denied. Run the companion for each quality. Inspect the saved files locally with `ffprobe -v error -show_entries stream=codec_type,width,height,codec_name -of json "FILE"`. Confirm sign-out prevents a new transfer. Do not share session data or debug logs.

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
