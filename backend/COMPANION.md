# StreamVault desktop companion

Use this only on your own computer, with media you have permission to download.
Public downloads on the website need no installation. The companion runs once
per command. It does not run a server or connect to StreamVault.

## Set up once

Install Python 3.11 or newer, FFmpeg and ffprobe on PATH. Open a terminal in the
repository's `backend` folder.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS or Linux**

```sh
python3 -m venv .venv
source .venv/bin/activate
```

Run these commands in the active environment. The requirements install
yt-dlp, its matching EJS scripts and Deno.

```sh
python -m pip install -r media-requirements.txt
python -m pip check
python check_runtime.py
```

If PowerShell blocks activation, use `.\.venv\Scripts\python.exe` in place
of `python` after creating the environment. No policy change is needed.

## Download

1. Use a dedicated browser profile that belongs to you. Sign in to YouTube
   directly in that profile and confirm playback. yt-dlp can read cookies
   for **all sites** in the selected profile. Account use may lead to
   restrictions or a ban. Never share profiles, passwords or cookies.
2. In Firefox, open `about:profiles` and note the last folder of the **Root
   Directory**. Use a regular tab outside containers. For Chrome, Edge, Brave
   or Chromium use the final folder of the profile path on the browser's
   version page, such as `Profile 1`. Close the browser before downloading.
3. This optional command-line utility is separate from the web interface.
   From the folder containing `companion.py`, run
   `python companion.py "https://youtu.be/HOfdboHvshg" 720p`.
   Substitute your own public video link and choose `480p`, `720p`, `1080p`,
   `mp3` or `audio` (original audio). Reactivate the environment in a new terminal.
4. Enter your browser and profile folder name locally. Check the video,
   quality and profile. Type uppercase `YES` to allow this download or press
   Enter to cancel. No consent or profile choice is remembered.

The companion uses [yt-dlp's browser integration](https://github.com/yt-dlp/yt-dlp#filesystem-options)
on this device. It authenticates directly with YouTube. It never exports a
cookie file. Finished files stay in your home Downloads folder. Partial
files are removed on normal exit, failure or cancellation.

## Troubleshooting

- **Profile unavailable** — Check the folder name and close the browser. Some
  browsers block local access. Try a dedicated Firefox profile without changing
  browser security settings.
- **Signed out or expired** — Sign in again directly on YouTube in that profile.
- **Verification or rate limit** — Stop and complete any checks in the browser.
  Wait before starting another command. There is no automatic resubmission.
- **No stream** — Run the runtime check and try another quality or audio.
  Video heights are upper bounds. The file name shows the selected height.
- **Interrupted process** — After the companion exits, remove any leftover
  incomplete `.streamvault-*` folder in Downloads. Keep finished files.
