# PolyStrata Manager v1.3.3

Windows desktop manager for launching and maintaining a local PolyStrata installation.

## Highlights
- Editable context length with K, M and Tokens units; bare numbers retain the legacy K-token interpretation.
- Manual show/hide control for the engine console window.
- Manual ZIP updater for GitHub Release source archives and main-branch snapshots.
- ZIP safety checks, SHA-256 display, optional GitHub metadata lookup, and offline archive inspection.
- Updates are staged in a sibling directory and run through PolyStrata's official `START-HERE.bat --update`; the old installation is retained if the update fails.

## Update notes
GitHub metadata lookup is optional and does not authenticate an arbitrary ZIP. The updater asks the user to confirm trust in the selected archive. PolyStrata's official updater may still need network access to update the engine or Python dependencies. A fully offline update may therefore fail; the existing installation is preserved.

## Requirements
- Windows 10/11
- Python 3.10+ with Tkinter

## Run
Extract the ZIP and double-click `Launch_Manager.bat`.

## Package
The release archive is `PolyStrata_Manager_v1.3.3-public.zip`.
