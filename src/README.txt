PolyStrata Local Model Manager v1.3.3

New in v1.3.3:
- Manual ZIP update for GitHub Releases source ZIP and main branch ZIP.
- Offline ZIP inspection, SHA-256 calculation, version detection, and extraction.
- Optional GitHub Release/Commit lookup. The user can skip network access entirely; network failure does not block local ZIP preparation.
- Extracts into a new sibling directory and runs the official START-HERE.bat --update.
- Keeps the old installation on failure; switches to the new directory only after success checks.
- Asks before deleting the old installation and blocks deletion when likely model data or model weights are found.
- ZIP path traversal, symlink, duplicate path, Windows path, entry-count, and expanded-size checks.
- Improved Python 3.10+ / Tkinter launcher detection. Launcher batch file is ASCII-only.

Offline note:
The manager's ZIP checks and extraction work offline. The official PolyStrata updater may still need network access to download an engine or Python dependencies. If those downloads fail, the old installation is kept and the manager does not switch to the incomplete update.

Security note:
The selected ZIP is not digitally signed or cryptographically authenticated by this manager. GitHub metadata is informational and does not prove that a manually selected ZIP matches a commit. The user must explicitly confirm trust in the selected ZIP before executing its update scripts.

Run START HERE:
Double-click the ASCII-only launcher file. Python 3.10+ with Tcl/Tk is required.
