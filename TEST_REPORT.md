# StreamVault authentication test report

16 December 2026 · Local Windows test run · `feature/user-authentication`

The requested branch already existed at `e09e826`. It contained the command-line
companion, pinned media dependencies and Render staging configuration. This
change restores the opt-in interface alongside background downloads, packages
the companion, checks JavaScript execution and extends failure handling and
tests. No deployment or merge was performed.

## Download results

ffprobe inspected the saved media. Each video had one audio track. Audio-only
files contained no video. The three local test columns below use generated
clips on a loopback HTTP server.

| Selection | Public YouTube, Sintel trailer | Local public | Protected, simulated profile | Protected, Firefox |
| --- | --- | --- | --- | --- |
| 480p | 640×272 VP9 + Opus | 854×480 | 854×480 | 854×480 |
| 720p | 1280×546 H.264 + Opus | 1280×720 | 1280×720 | 1280×720 |
| 1080p | 1920×818 H.264 + Opus | 1920×1080 | 1920×1080 | 1920×1080 |
| Audio | Opus | AAC | AAC | AAC |

- `python -m tests.live_public` passed all four requests via Flask's
  synchronous `/download` route to [YouTube](https://www.youtube.com/watch?v=HOfdboHvshg).
  This route used yt-dlp directly. The existing background demo for this ID
  uses the publisher's original file. The video selections are maximum
  heights, and the widescreen sources are below those limits. The test also
  checked the actual heights in the download names.
- `python -m tests.browser_transfer` used headless Firefox and yt-dlp's
  browser reader with disposable profiles. The loopback server issued a test
  session. The test substituted a local extractor for YouTube and supplied
  the consent answers programmatically. A second signed-out Firefox profile
  could not reuse the first session. The protected endpoint also rejected
  anonymous access in the offline suite. No personal browser session was used.
- `python -m tests.compare_downloads` ran the existing optional benchmark
  with [Big Buck Bunny](https://www.youtube.com/watch?v=YE7VzlLtp-4). yt-dlp
  produced 854×480 in 20.97 s and 1280×720 in 24.77 s, both AV1 + AAC.
  Aggregate peak process memory measured 405.3 and 429.2 MiB on Windows.
  The comparison library, pytubefix, succeeded at 480p and returned HTTP 403
  at 720p. The benchmark stopped as designed before either 1080p trial.
  All four attempted trials reported successful cleanup. The comparison
  dependency is confined to testing.

## Regression and privacy checks

- `python -m pip check` passed. Both `python -m backend.check_runtime` and
  the standalone script detected FFmpeg and ffprobe 9.0.1, yt-dlp 2026.12.12,
  EJS 0.9.0 and Deno 2.9.9. Deno executed JavaScript and returned the expected version.
- `python -m unittest discover -v` passed 28 tests, up from 23 at baseline.
  Coverage includes consent, malformed input, signed-out and inaccessible
  profiles, expiry, verification, unavailable formats, redaction, rejection
  of web authentication parameters, ZIP contents, one-time file claims,
  storage, disconnect cleanup and job expiry. Both public and companion
  downloads stopped after one HTTP 429 in loopback tests.
- `python -m tests.ui_smoke` passed in headless Chrome at 320×568, 390×844,
  1024×768 and 1440×900. The first run timed out during a gap of more than
  three minutes in the HTTP log. A full rerun passed with unchanged timeouts.
  Tests cover all four choices in both modes, local command generation,
  clipboard fallback, reset, the demo, browser downloads, verification
  messaging and horizontal overflow. Public jobs here use a test backend.

## Remaining release checks

Live authenticated YouTube playback remains unverified. No dedicated
authorized YouTube test session was supplied. A consenting tester can follow
[the local guide](backend/COMPANION.md) with their own dedicated profile
and an authorized access-controlled video. Confirm that cancelling does
not start a transfer. Verify saved files locally with
`ffprobe -v error -show_entries stream=codec_type,codec_name,width,height -of json "FILE"`.
Keep all profile details and account data on the device.

The local results do not establish a production success rate. Browser access
depends on the operating system and browser. Chrome UI testing did not exercise
Chromium profile authentication. Render network access and memory usage
remain unverified for this revision. Check staging before release, including
the runtime check, background delivery, peak memory and cleanup. Do not
configure an account or browser profile on Render.
