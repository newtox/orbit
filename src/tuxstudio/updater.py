import hashlib
import json
import os
import re
import ssl
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__

REPO = "newtox/tuxstudio"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"
CA_FILES = ("/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem")
CHUNK = 256 * 1024
TIMEOUT = 15


class UpdateError(Exception):
    pass


class Cancelled(UpdateError):
    pass


@dataclass
class Release:
    version: str
    notes: str
    page: str
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    sha256: str = ""


def parse_version(text):
    """Turns a version like 1.2.3 or v1.2-beta into a tuple of three numbers for comparing."""
    numbers = re.findall(r"\d+", str(text).split("-")[0])
    return tuple(int(n) for n in numbers[:3]) + (0,) * (3 - len(numbers[:3]))


def is_newer(candidate, current=__version__):
    return parse_version(candidate) > parse_version(current)


def ssl_context():
    """An SSL context that also loads the system's CA files.
    The AppImage may bring no or outdated certificates of its own.
    """
    context = ssl.create_default_context()
    for path in CA_FILES:
        if os.path.isfile(path):
            try:
                context.load_verify_locations(path)
            except (OSError, ssl.SSLError):
                continue
    return context


def open_url(url, opener=None):
    """Opens a URL with our User-Agent.

    Args:
        url: The URL.
        opener: Replaces urlopen, for tests.
    """
    request = urllib.request.Request(url, headers={
        "User-Agent": f"TuxStudio/{__version__}",
        "Accept": "application/vnd.github+json" if url.startswith("https://api.github.com") else "*/*",
    })
    if opener is not None:
        return opener(request)
    return urllib.request.urlopen(request, timeout=TIMEOUT, context=ssl_context())


def parse_release(data):
    """Reads a release from the GitHub API with its x86_64 AppImage and checksum, if it has one.

    Raises:
        UpdateError: If the release has no version.
    """
    version = str(data.get("tag_name", "")).lstrip("v")
    if not version:
        raise UpdateError("no version in release")
    release = Release(version=version, notes=str(data.get("body") or "").strip(),
                      page=str(data.get("html_url") or RELEASES_URL))
    for asset in data.get("assets") or []:
        name = str(asset.get("name", ""))
        if name.endswith("x86_64.AppImage"):
            digest = str(asset.get("digest") or "")
            release.asset_name = name
            release.asset_url = str(asset.get("browser_download_url", ""))
            release.asset_size = int(asset.get("size") or 0)
            release.sha256 = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
            break
    return release


def latest_release(opener=None):
    """Fetches the latest release from GitHub.

    Raises:
        UpdateError: If it can't be fetched or read.
    """
    try:
        with open_url(API_URL, opener) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as e:
        raise UpdateError(str(e)) from e
    return parse_release(data)


def current_appimage():
    """The path of the running AppImage, or None if TuxStudio doesn't run as an AppImage."""
    path = os.environ.get("APPIMAGE")
    return Path(path) if path else None


def can_install(path=None):
    """Whether the AppImage can be replaced, which needs write access to it and its folder."""
    path = path or current_appimage()
    return bool(path) and path.is_file() and os.access(path, os.W_OK) and os.access(path.parent, os.W_OK)


def download(release, current, progress=None, cancelled=None, opener=None):
    """Downloads the new AppImage next to the current one and replaces it.
    Checks size, checksum and that it's an executable before replacing anything.

    Args:
        release: The release to install.
        current: The running AppImage.
        progress: Called with the bytes done and the total.
        cancelled: Returns True when the user cancelled.
        opener: Replaces urlopen, for tests.

    Returns:
        The path of the AppImage.

    Raises:
        UpdateError: If the download fails or doesn't check out.
        Cancelled: If the user cancelled.
    """
    if not release.asset_url:
        raise UpdateError("the release has no AppImage")
    part = current.with_name(f".{current.name}.part")
    digest = hashlib.sha256()
    done = 0
    try:
        with open_url(release.asset_url, opener) as response, open(part, "wb") as out:
            total = release.asset_size or int(response.headers.get("Content-Length") or 0)
            while True:
                if cancelled is not None and cancelled():
                    raise Cancelled("cancelled")
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
        if release.asset_size and done != release.asset_size:
            raise UpdateError(f"incomplete download ({done} of {release.asset_size} bytes)")
        if release.sha256 and digest.hexdigest() != release.sha256.lower():
            raise UpdateError("checksum mismatch")
        with open(part, "rb") as f:
            if f.read(4) != b"\x7fELF":
                raise UpdateError("the download is not an AppImage")
        os.chmod(part, 0o755)
        os.replace(part, current)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return current


def clean_environment(env):
    """A copy of the environment without the AppImage's variables and paths,
    so a program started from it doesn't use the old AppImage's libraries.
    """
    env = dict(env)
    appdir = env.get("APPDIR", "")
    for key in ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "APPIMAGE_UUID"):
        env.pop(key, None)
    if appdir:
        for key, value in list(env.items()):
            if appdir not in value:
                continue
            parts = [p for p in value.split(os.pathsep) if appdir not in p]
            if parts:
                env[key] = os.pathsep.join(parts)
            else:
                env.pop(key)
    return env


def relaunch_command():
    """The command that starts this TuxStudio again: the AppImage, or Python with the module."""
    current = current_appimage()
    if current is not None:
        return [str(current)]
    return [sys.executable, "-m", "tuxstudio"]
