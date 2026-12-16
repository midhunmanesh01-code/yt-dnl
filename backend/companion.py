"""Interactive one-download companion. No server, persistent state or upload."""
import argparse
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .media import DownloadError, QUALITIES, download, video_id
else:
    from media import DownloadError, QUALITIES, download, video_id

BROWSERS = ("firefox", "chrome", "edge", "brave", "chromium")


def consent(identifier, quality):
    print(f"Video https://www.youtube.com/watch?v={identifier} | {quality}")
    print("Use your own dedicated profile, signed in to YouTube. Only download authorized content.")
    browser = input(f"Browser ({', '.join(BROWSERS)}) > ").strip().lower()
    if browser not in BROWSERS:
        raise DownloadError("Choose one of the listed browsers.")
    if browser == "firefox":
        print("See about:profiles for your root folder name. Use the default container.")
    else:
        print("Use the last folder of your browser's profile path, e.g. Default or Profile 1.")
    profile = input("Your profile folder name > ").strip()
    if not re.fullmatch(r"[\w-][\w. -]{0,127}", profile) or profile.endswith("."):
        raise DownloadError("Enter a profile folder name without a path.")
    print(f"Allow yt-dlp to read cookies from your {browser} profile {profile} for this one download?")
    print("yt-dlp can read cookies for all sites in this profile. Use a dedicated profile. "
          "Your session is used directly with YouTube and never sent to StreamVault. "
          "Using your account may lead to restrictions or a ban.")
    if input("Type YES to continue, or press Enter to cancel > ").strip() != "YES":
        return None
    return (browser, profile, None, "none" if browser == "firefox" else None)


def save(source, destination):
    # Reserve a unique output name before the atomic move on the same volume.
    for n in range(1000):
        target = destination if not n else destination.with_stem(f"{destination.stem} ({n})")
        try:
            target.touch(exist_ok=False)
        except FileExistsError:
            continue
        try:
            os.replace(source, target)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return target
    raise DownloadError("Too many files with this title. Rename an older download and try again.")


def main(argv=None):
    if os.getenv("RENDER") or os.getenv("RENDER_SERVICE_NAME"):
        print("Run the companion on your own computer.", file=sys.stderr)
        return 1
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument("quality", choices=QUALITIES)
    args = parser.parse_args(argv)
    try:
        identifier = video_id(args.url)
        browser = consent(identifier, args.quality)
        if not browser:
            print("Cancelled. No browser access requested.")
            return 0
        output = Path.home() / "Downloads"
        output.mkdir(exist_ok=True)
        print("Downloading on this device...")
        with TemporaryDirectory(prefix=".streamvault-", dir=output) as folder:
            source, name = download(identifier, args.quality, Path(folder), browser=browser)
            target = save(source, output / name)
        print(f"Saved to Downloads: {target.name}")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("Cancelled.")
    except DownloadError as exc:
        print(str(exc), file=sys.stderr)
    except OSError:
        print("Could not save the file. Check free space and Downloads permissions.", file=sys.stderr)
    except Exception:
        print("Download failed. Check your local installation.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
