Use MHUR Collector to save your personal match results locally and review them offline.

## Requirements

Install [Hatch](https://hatch.pypa.io/) and CPython 3.14. You can read saved results and run recovery commands without recording tools.

### Windows recording

- Use Windows x64 with CPython 3.14.11 x64 and the Steam release of My Hero Ultra Rumble.
- Install [Wireshark 4.6.10 for Windows x64](https://www.wireshark.org/download/win64/all-versions/) with Dumpcap. The collector verifies the SHA-256 of `C:\Program Files\Wireshark\dumpcap.exe` against `durable_capture.PIN` before recording. A mismatch stops startup. You can leave the GUI closed and omit TShark.
- Include [Npcap](https://npcap.com/) in the installer. It bundles version 1.89. The collector checks for `C:\Windows\System32\Npcap\wpcap.dll` without enforcing a version.

See the [Windows installer guide](https://www.wireshark.org/docs/wsug_html_chunked/ChBuildInstallWinInstall.html) and [release checksums](https://www.wireshark.org/download/SIGNATURES-4.6.10.txt).

The project is licensed under [AGPL-3.0-only](LICENSE). Third-party software retains its own license terms.

## Installation

Open PowerShell in the checkout. The first command installs the collector without development tools. Check that help lists six commands.

```powershell
hatch run play:mhur-collector --help
hatch shell play
```

After updating the checkout, exit the shell and run `hatch env remove play` to discard the old installation. Repeat the installation commands to load the updated code. Hatch keeps your history and settings outside this environment.

## Set up recording

In the activated shell, run `mhur-collector settings` to see the current Steam library and adapter. These settings apply to every profile in this store. Stop tracking before changing them. The defaults are `C:\Program Files (x86)\Steam` and automatic adapter selection (`auto`).

```powershell
mhur-collector settings --steam-base "D:\SteamLibrary"
mhur-collector settings --adapter Ethernet
```

Use the local drive folder containing `steamapps`. The collector checks the running process against the fixed game path inside that library. Settings accept `Wi-Fi`, `Ethernet` and `auto` in any letter case. Existing installations keep their saved adapter. Run `mhur-collector settings --adapter auto` to switch back to automatic selection and keep your Steam library. To restore both defaults, run `mhur-collector settings --reset`. See [adapter selection and setup](docs/history.md#choose-a-network-adapter).

## Track and review matches

Running `start` confirms you have permission to observe the local game’s owned UDP traffic for this session. The default profile is `p1`. The collector checks setup and tracks in the foreground. While tracking, the collector processes supported inputs and saves results automatically. A saved or updated result is ready to read in history.

Press Ctrl+C in the same terminal and wait for tracking and processing to stop. Shutdown closes the feed. No worker runs after exit.

```powershell
mhur-collector start
mhur-collector history
mhur-collector detail 1
```

Replace `1` with an ID from history. Add `--json` to either reader for machine output. To separate accounts, add the same `--profile` alias to every match command. To retain private result inputs for recovery, add `--diagnostics` to start. The collector keeps transient packets in memory by default.

Temporary status and settings work uses private same-volume directories. Exit and Ctrl+C remove them when the OS permits deletion. A later writer removes verified app-owned orphans after a crash. Unverified files and links stay untouched.

Only opted-in assembled result inputs enter the recovery cache. They expire 24 hours from original creation and share a 256 MiB limit that evicts oldest eligible inputs first. The collector sweeps at launch, before reparse and within 60 seconds during an active watch, including without diagnostics. Files can remain on disk during downtime. Locks or failed cleanup can delay deletion after restart. Blocked files stay counted, other removable expired files are swept, and expired inputs are never reused. Status staging pauses while an orphan is blocked. Saved history and minimized pending writes remain separate. No background service runs. See [storage and recovery](docs/history.md#storage-and-recovery) for limits and failure handling.

## Recover results

For interrupted work, stop tracking first. Run `reparse` with the same alias to retry pending writes and decode available temporary results. Check history before removing that profile's temporary inputs.

```powershell
mhur-collector reparse
mhur-collector clear-cache
```

Windows stores results in `%LOCALAPPDATA%\MHURCollector\data` and temporary inputs in `%LOCALAPPDATA%\MHURCollector\cache`. Keep both private. See [history and recovery](docs/history.md) for earlier installations, other platforms, expiry, setup checks and match interpretation.

## Development

Run these from the checkout outside the play shell. Hatch installs the pinned quality tools in the default environment. See the [automated checks](docs/testing.md) for synthetic coverage and the limits of offline verification.

```powershell
hatch run test
hatch run check
hatch run pre-commit run --all-files
```
