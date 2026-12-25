"""Windows 11 system controls: audio, media keys, brightness, lock, battery, screenshot."""

from __future__ import annotations

import ctypes
import logging
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    import psutil  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional dependency
    psutil = None

logger = logging.getLogger(__name__)

# Virtual key codes
KEYEVENTF_KEYUP = 0x0002
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3


def _get_user32() -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    return getattr(windll, "user32", None) if windll is not None else None


def _tap_vk(vk_code: int) -> bool:
    """Press and release a single virtual key via user32.keybd_event."""
    user32 = _get_user32()
    if user32 is None:
        return False
    user32.keybd_event(vk_code, 0, 0, 0)
    user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)
    return True


@contextmanager
def _endpoint_volume() -> Iterator[Any | None]:
    """Yield a pycaw IAudioEndpointVolume interface if available, else None."""
    if sys.platform != "win32":
        yield None
        return

    try:
        import comtypes  # type: ignore[import-not-found]
        from comtypes import CLSCTX_ALL  # type: ignore[import-not-found]
        from pycaw.pycaw import (  # type: ignore[import-not-found]
            AudioUtilities,
            IAudioEndpointVolume,
        )
    except ImportError:
        yield None
        return

    com_initialized = False
    try:
        comtypes.CoInitialize()
        com_initialized = True
        devices = AudioUtilities.GetSpeakers()
        endpoint = getattr(devices, "EndpointVolume", None)
        if endpoint is None:
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            endpoint = ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
        yield endpoint
    except Exception as exc:
        logger.debug("pycaw endpoint volume unavailable: %s", exc)
        yield None
    finally:
        if com_initialized:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass


class SystemControls:
    """Controls Windows 11 audio, media playback, display brightness, power, and capture."""

    def get_volume(self) -> dict[str, Any]:
        """Return current master volume (0-100) and mute state if available."""
        with _endpoint_volume() as endpoint:
            if endpoint is None:
                return {"available": False, "volume": None, "muted": None}
            level = round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)
            muted = bool(endpoint.GetMute())
            return {"available": True, "volume": level, "muted": muted}

    def set_volume(self, level: int) -> dict[str, Any]:
        """Set master volume to an integer percentage (0-100)."""
        clamped = max(0, min(100, int(level)))
        with _endpoint_volume() as endpoint:
            if endpoint is not None:
                endpoint.SetMasterVolumeLevelScalar(clamped / 100.0, None)
                return {
                    "success": True,
                    "message": f"Volume set to {clamped}%.",
                    "volume": clamped,
                    "backend": "pycaw",
                }
        return {
            "success": False,
            "message": "Direct volume level requires pycaw on Windows.",
            "volume": clamped,
        }

    def volume_up(self, step: int = 10) -> dict[str, Any]:
        """Increase master volume by step% (pycaw) or tap VK_VOLUME_UP."""
        with _endpoint_volume() as endpoint:
            if endpoint is not None:
                current = round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)
                target = max(0, min(100, current + int(step)))
                endpoint.SetMasterVolumeLevelScalar(target / 100.0, None)
                return {
                    "success": True,
                    "message": f"Volume increased to {target}%.",
                    "volume": target,
                    "backend": "pycaw",
                }
        if _tap_vk(VK_VOLUME_UP):
            return {
                "success": True,
                "message": "Volume increased.",
                "backend": "keybd_event",
            }
        return {"success": False, "message": "Volume control unavailable."}

    def volume_down(self, step: int = 10) -> dict[str, Any]:
        """Decrease master volume by step% (pycaw) or tap VK_VOLUME_DOWN."""
        with _endpoint_volume() as endpoint:
            if endpoint is not None:
                current = round(float(endpoint.GetMasterVolumeLevelScalar()) * 100)
                target = max(0, min(100, current - int(step)))
                endpoint.SetMasterVolumeLevelScalar(target / 100.0, None)
                return {
                    "success": True,
                    "message": f"Volume decreased to {target}%.",
                    "volume": target,
                    "backend": "pycaw",
                }
        if _tap_vk(VK_VOLUME_DOWN):
            return {
                "success": True,
                "message": "Volume decreased.",
                "backend": "keybd_event",
            }
        return {"success": False, "message": "Volume control unavailable."}

    def mute_audio(self, mute: bool | None = None) -> dict[str, Any]:
        """Mute, unmute, or toggle audio mute."""
        with _endpoint_volume() as endpoint:
            if endpoint is not None:
                target_mute = (not bool(endpoint.GetMute())) if mute is None else bool(mute)
                endpoint.SetMute(int(target_mute), None)
                state_str = "muted" if target_mute else "unmuted"
                return {
                    "success": True,
                    "message": f"Audio {state_str}.",
                    "muted": target_mute,
                    "backend": "pycaw",
                }
        if _tap_vk(VK_VOLUME_MUTE):
            return {
                "success": True,
                "message": "Toggled audio mute.",
                "backend": "keybd_event",
            }
        return {"success": False, "message": "Mute control unavailable."}

    def media_play_pause(self) -> dict[str, Any]:
        """Toggle media play/pause via VK_MEDIA_PLAY_PAUSE."""
        if _tap_vk(VK_MEDIA_PLAY_PAUSE):
            return {"success": True, "message": "Toggled media play/pause."}
        return {"success": False, "message": "Media key control requires Windows."}

    def media_next(self) -> dict[str, Any]:
        """Skip to next media track via VK_MEDIA_NEXT_TRACK."""
        if _tap_vk(VK_MEDIA_NEXT_TRACK):
            return {"success": True, "message": "Skipped to next track."}
        return {"success": False, "message": "Media key control requires Windows."}

    def media_prev(self) -> dict[str, Any]:
        """Go to previous media track via VK_MEDIA_PREV_TRACK."""
        if _tap_vk(VK_MEDIA_PREV_TRACK):
            return {"success": True, "message": "Returned to previous track."}
        return {"success": False, "message": "Media key control requires Windows."}

    def media_stop(self) -> dict[str, Any]:
        """Stop media playback via VK_MEDIA_STOP."""
        if _tap_vk(VK_MEDIA_STOP):
            return {"success": True, "message": "Stopped media playback."}
        return {"success": False, "message": "Media key control requires Windows."}

    def get_brightness(self) -> dict[str, Any]:
        """Query current internal display brightness via WMI CIM."""
        if sys.platform != "win32":
            return {"available": False, "brightness": None}
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness",
                ],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out.isdigit():
                return {"available": True, "brightness": int(out)}
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("Brightness query failed: %s", exc)
        return {"available": False, "brightness": None}

    def set_brightness(self, level: int) -> dict[str, Any]:
        """Set display brightness (0-100) via PowerShell CIM WmiMonitorBrightnessMethods."""
        if sys.platform != "win32":
            return {"success": False, "message": "Brightness control requires Windows."}
        clamped = max(0, min(100, int(level)))
        ps_cmd = (
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods; "
            "if (-not $m) { exit 2 }; "
            f"$m | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1; Brightness={clamped}}} | Out-Null"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return {
                "success": False,
                "message": f"Brightness adjustment failed: {exc}",
            }

        if proc.returncode != 0:
            err = (proc.stderr or "").strip() or "Unsupported display (external monitor)."
            return {
                "success": False,
                "message": f"Brightness control unsupported or failed: {err}",
            }
        return {
            "success": True,
            "message": f"Brightness set to {clamped}%.",
            "brightness": clamped,
        }

    def lock_screen(self) -> dict[str, Any]:
        """Lock the Windows workstation."""
        user32 = _get_user32()
        if user32 is None:
            return {"success": False, "message": "Lock screen requires Windows."}
        ok = bool(user32.LockWorkStation())
        return {
            "success": ok,
            "message": "Workstation locked." if ok else "Failed to lock workstation.",
        }

    def battery_status(self) -> dict[str, Any]:
        """Return battery percentage, charging state, and remaining seconds."""
        if psutil is None:
            return {"available": False, "message": "psutil not installed."}
        try:
            batt = psutil.sensors_battery()
        except Exception as exc:
            return {"available": False, "message": f"Battery query failed: {exc}"}
        if batt is None:
            return {"available": False, "message": "No battery detected."}
        return {
            "available": True,
            "percent": round(float(batt.percent), 1),
            "power_plugged": bool(batt.power_plugged),
            "secsleft": int(batt.secsleft) if batt.secsleft is not None else None,
        }

    def take_screenshot(self, save_path: str | None = None) -> dict[str, Any]:
        """Capture the primary screen using mss or PIL.ImageGrab."""
        if save_path:
            out_path = Path(save_path)
        else:
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            out_path = Path.home() / "Pictures" / f"jarvis_screenshot_{ts}.png"
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # Try mss first
        try:
            import mss  # type: ignore[import-not-found]
            import mss.tools  # type: ignore[import-not-found]

            with mss.mss() as sct:
                monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                shot = sct.grab(monitor)
                mss.tools.to_png(shot.rgb, shot.size, output=str(out_path))
                return {
                    "success": True,
                    "message": f"Screenshot saved to {out_path}.",
                    "path": str(out_path),
                    "width": shot.width,
                    "height": shot.height,
                    "backend": "mss",
                }
        except ImportError:
            pass
        except Exception as exc:
            logger.debug("mss screenshot failed, trying PIL.ImageGrab: %s", exc)

        # Fallback to PIL.ImageGrab
        try:
            from PIL import ImageGrab  # type: ignore[import-not-found]

            img = ImageGrab.grab()
            img.save(str(out_path))
            return {
                "success": True,
                "message": f"Screenshot saved to {out_path}.",
                "path": str(out_path),
                "width": img.width,
                "height": img.height,
                "backend": "pil",
            }
        except ImportError:
            return {
                "success": False,
                "message": "Neither mss nor Pillow is installed for screenshots.",
            }
        except Exception as exc:
            return {
                "success": False,
                "message": f"Screenshot failed: {exc}",
            }
