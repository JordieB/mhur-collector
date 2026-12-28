# MHUR Collector

An unofficial local collector and offline parser for MHUR personal match results.

## Requirements

Use CPython 3.14.11 on Windows x64 for recording. The supported game installation and Wi-Fi adapter must match the configuration in `src/mhur_collector/durable_capture.py`. The recorder checks the pinned Wireshark dumpcap executable and requires Npcap. See [Wireshark](https://www.wireshark.org/) and [Npcap](https://npcap.com/) for installation and license information.

The project is licensed under [AGPL-3.0-only](LICENSE). Third-party software retains its own license terms.

## Installation

Install Hatch, open PowerShell in the checkout and run the following.

```powershell
hatch env create
hatch run mhur-collector --help
```

## Set up recording

Run `hatch run mhur-collector settings` to see the current Steam library and adapter. These settings apply to every profile in this store. Stop tracking before changing them. The defaults are `C:\Program Files (x86)\Steam` and Wi-Fi.

```powershell
hatch run mhur-collector settings --steam-base "D:\SteamLibrary"
hatch run mhur-collector settings --adapter Ethernet
hatch run mhur-collector settings --reset
```

## Track and review matches

Running `start` confirms you have permission to observe the local game’s owned UDP traffic for this session. The default profile is `p1`. The collector checks setup and tracks in the foreground. While tracking, the collector processes supported inputs and saves results automatically. A saved or updated result is ready to read in history.

Press Ctrl+C in the same terminal and wait for tracking and processing to stop. Shutdown closes the feed. No worker runs after exit.

```powershell
hatch run mhur-collector start
```

To use shorter commands from this same Hatch environment, enter `hatch shell` in the checkout. Inside that shell run the following as needed.

```powershell
mhur-collector start
mhur-collector history
mhur-collector detail 1
```

Replace `1` with an ID from history. Add `--json` to either reader for machine output. To separate accounts, add the same `--profile` alias to every command. To retain private result inputs for recovery, add `--diagnostics` to start. The collector keeps transient packets in memory by default.

## Recover results

For interrupted work, stop tracking first. Run `reparse` with the same alias to retry pending writes and decode available temporary results. Check history before removing that profile's temporary inputs.

```powershell
mhur-collector reparse
mhur-collector clear-cache
```

Windows stores results in `%LOCALAPPDATA%\MHURCollector\data` and temporary inputs in `%LOCALAPPDATA%\MHURCollector\cache`. Keep both private. See [history and recovery](docs/history.md) for earlier installations, other platforms, expiry, setup checks and match interpretation.

## Development

See the [automated checks](docs/testing.md) for synthetic coverage and the limits of offline verification.

```powershell
hatch run test
hatch run check
hatch run pre-commit run --all-files
```
