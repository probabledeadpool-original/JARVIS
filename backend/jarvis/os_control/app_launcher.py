"""Three-tier Windows 11 application discovery and safe launcher."""

from __future__ import annotations

import difflib
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Built-in Windows 11 aliases: normalized alias -> executable or URI
BUILTIN_APP_ALIASES: dict[str, str] = {
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "notepad": "notepad.exe",
    "mspaint": "mspaint.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "wt": "wt.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "powershell": "powershell.exe",
    "taskmgr": "taskmgr.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "vscode": "code",
    "code": "code",
    "vs code": "code",
    "visual studio code": "code",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "spotify": "spotify",
    "snipping tool": "SnippingTool.exe",
    "control panel": "control.exe",
}

_LEADING_FILLERS = ("open ", "launch ", "start ", "run ", "execute ", "the ")
_TRAILING_FILLERS = (" application", " app", " program")


@dataclass(frozen=True)
class AppEntry:
    """Discovered application metadata."""

    name: str
    target: str
    source: str  # "builtin" | "start_menu" | "uwp"

    def to_dict(self) -> dict[str, Any]:
        """Serialize entry to a JSON-friendly dictionary."""
        return asdict(self)


def normalize_app_query(query: str) -> str:
    """Strip common conversational filler words from an app query."""
    cleaned = " ".join(query.strip().lower().split())
    changed = True
    while changed and cleaned:
        changed = False
        for prefix in _LEADING_FILLERS:
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix) :].strip()
                changed = True
        for suffix in _TRAILING_FILLERS:
            if cleaned.endswith(suffix):
                cleaned = cleaned[: -len(suffix)].strip()
                changed = True
    return cleaned


class AppLauncher:
    """Discovers Windows 11 apps across 3 tiers and launches them safely."""

    def __init__(self) -> None:
        self._cache: dict[str, AppEntry] | None = None
        self._uwp_allowlist: set[str] = set()

    def _scan_start_menu(self) -> dict[str, AppEntry]:
        entries: dict[str, AppEntry] = {}
        roots: list[Path] = []
        for env_var in ("ProgramData", "APPDATA"):
            base = os.environ.get(env_var)
            if base:
                roots.append(
                    Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
                )

        for root in roots:
            try:
                if not root.exists():
                    continue
                for dirpath, _, filenames in os.walk(root):
                    for filename in filenames:
                        if not filename.lower().endswith(".lnk"):
                            continue
                        full_path = str(Path(dirpath) / filename)
                        stem = Path(filename).stem.strip()
                        key = stem.lower()
                        if key and key not in entries:
                            entries[key] = AppEntry(
                                name=stem, target=full_path, source="start_menu"
                            )
            except (PermissionError, OSError) as exc:
                logger.debug("Skipping Start Menu path %s: %s", root, exc)

        return entries

    def _scan_uwp_apps(self) -> tuple[dict[str, AppEntry], set[str]]:
        entries: dict[str, AppEntry] = {}
        allowlist: set[str] = set()
        if sys.platform != "win32":
            return entries, allowlist

        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "Get-StartApps | ConvertTo-Json -Compress",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.debug("UWP app discovery failed: %s", exc)
            return entries, allowlist

        raw_out = (proc.stdout or "").strip()
        if proc.returncode != 0 or not raw_out:
            return entries, allowlist

        try:
            parsed = json.loads(raw_out)
        except (ValueError, json.JSONDecodeError) as exc:
            logger.debug("Failed to parse Get-StartApps JSON: %s", exc)
            return entries, allowlist

        items = [parsed] if isinstance(parsed, dict) else parsed
        if not isinstance(items, list):
            return entries, allowlist

        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("Name") or "").strip()
            app_id = str(item.get("AppID") or "").strip()
            if not name or not app_id:
                continue
            allowlist.add(app_id)
            key = name.lower()
            if key not in entries:
                entries[key] = AppEntry(name=name, target=app_id, source="uwp")

        return entries, allowlist

    def discover_apps(self, refresh: bool = False) -> dict[str, AppEntry]:
        """Discover apps across Built-in aliases, Start Menu .lnk, and UWP StartApps."""
        if self._cache is not None and not refresh:
            return self._cache

        merged: dict[str, AppEntry] = {}
        for alias, target in BUILTIN_APP_ALIASES.items():
            merged[alias] = AppEntry(name=alias, target=target, source="builtin")

        start_menu_apps = self._scan_start_menu()
        for key, entry in start_menu_apps.items():
            merged.setdefault(key, entry)

        uwp_apps, uwp_allowlist = self._scan_uwp_apps()
        for key, entry in uwp_apps.items():
            merged.setdefault(key, entry)

        self._cache = merged
        self._uwp_allowlist = uwp_allowlist
        return merged

    def list_apps(self, refresh: bool = False) -> list[dict[str, Any]]:
        """Return all discovered apps as serializable dicts."""
        apps = self.discover_apps(refresh=refresh)
        return [entry.to_dict() for entry in apps.values()]

    def resolve_app(self, query: str) -> AppEntry | None:
        """Resolve a user query to an AppEntry using exact, prefix, substring, or fuzzy match."""
        cleaned = normalize_app_query(query)
        if not cleaned:
            return None

        apps = self.discover_apps()
        if cleaned in apps:
            return apps[cleaned]

        keys = list(apps.keys())

        # Prefix match (prefer shortest key for specificity)
        prefix_matches = sorted(
            (k for k in keys if k.startswith(cleaned)), key=len
        )
        if prefix_matches:
            return apps[prefix_matches[0]]

        # Substring match
        substring_matches = sorted(
            (k for k in keys if cleaned in k), key=len
        )
        if substring_matches:
            return apps[substring_matches[0]]

        # Fuzzy match via difflib
        close = difflib.get_close_matches(cleaned, keys, n=1, cutoff=0.6)
        if close:
            return apps[close[0]]

        return None

    def launch_app(self, query: str) -> dict[str, Any]:
        """Resolve and safely launch an application without shell=True."""
        entry = self.resolve_app(query)
        if entry is None:
            return {
                "success": False,
                "message": f"Application '{query}' not found.",
                "query": query,
            }

        try:
            if entry.source == "uwp":
                if entry.target not in self._uwp_allowlist:
                    return {
                        "success": False,
                        "message": f"UWP AppID '{entry.target}' is not in the discovered allowlist.",
                        "app": entry.to_dict(),
                    }
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{entry.target}"])
            elif entry.source == "start_menu":
                startfile = getattr(os, "startfile", None)
                if callable(startfile):
                    startfile(entry.target)
                else:
                    subprocess.Popen(["explorer.exe", entry.target])
            else:
                # Built-in alias (URI or executable)
                if entry.target.endswith(":"):
                    startfile = getattr(os, "startfile", None)
                    if callable(startfile):
                        startfile(entry.target)
                    else:
                        subprocess.Popen(["explorer.exe", entry.target])
                else:
                    resolved = shutil.which(entry.target) or entry.target
                    subprocess.Popen([resolved])
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Failed to launch %s (%s): %s", entry.name, entry.target, exc)
            return {
                "success": False,
                "message": f"Failed to launch {entry.name}: {exc}",
                "app": entry.to_dict(),
            }

        return {
            "success": True,
            "message": f"Launched {entry.name}.",
            "app": entry.to_dict(),
        }
