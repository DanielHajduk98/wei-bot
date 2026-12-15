"""FFmpeg for voice playback. discord.py ships libopus on Windows."""

from __future__ import annotations

import logging
import shutil
import subprocess

log = logging.getLogger("helios")


def ffmpeg_executable(configured: str | None) -> str:
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
    except ImportError:
        return "ffmpeg"
    return imageio_ffmpeg.get_ffmpeg_exe()


def ffmpeg_ready(executable: str) -> bool:
    try:
        subprocess.run(
            [executable, "-version"],
            capture_output=True,
            check=True,
            timeout=15,
        )
        encoders = subprocess.run(
            [executable, "-hide_banner", "-encoders"],
            capture_output=True,
            check=True,
            timeout=15,
        )
    except Exception:
        log.error(
            "ffmpeg not runnable (%s). Voice wei needs it. "
            "Install ffmpeg, set FFMPEG_PATH, or pip install imageio-ffmpeg.",
            executable,
        )
        return False
    if b"libopus" not in encoders.stdout:
        log.error("ffmpeg at %s has no libopus encoder, so voice wei cannot play", executable)
        return False
    return True
