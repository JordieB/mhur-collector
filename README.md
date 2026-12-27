# MHUR Collector

An unofficial local collector and offline parser for MHUR personal match results.

## Requirements

Use CPython 3.14.11 on Windows x64 for recording. The supported game installation and Wi-Fi adapter must match the configuration in `src/mhur_collector/durable_capture.py`. The recorder checks the pinned Wireshark dumpcap executable and requires Npcap. See [Wireshark](https://www.wireshark.org/) and [Npcap](https://npcap.com/) for installation and license information.

The project is licensed under [AGPL-3.0-only](LICENSE). Third-party software retains its own license terms.

## Installation

From the checkout with Hatch installed, run the following in PowerShell.

```powershell
hatch env create
hatch shell
mhur-collector --help
```

## Track and review matches

Choose a private alias like `p1` for one account. Start only with permission to observe the local game's owned UDP traffic. The collector checks setup and tracks in the foreground. While tracking, the collector processes supported inputs and saves results automatically. A saved or updated result is ready to read in history.

Press Ctrl+C in the same terminal and wait for tracking and processing to stop. Shutdown closes the feed. No worker runs after exit.

```powershell
mhur-collector start --profile p1 --accept-owned-udp
mhur-collector history --profile p1 --text
mhur-collector detail 1 --profile p1 --text
```

Replace `1` with an ID from history. To retain private result inputs for recovery, add `--diagnostics` to start. The collector keeps transient packets in memory by default.

## Recover results

For interrupted work, stop tracking first. Run `reparse` with the same alias to retry pending writes and decode available temporary results. Check history before removing that profile's temporary inputs.

```powershell
mhur-collector reparse --profile p1
mhur-collector clear-cache --profile p1
```

Windows stores results in `%LOCALAPPDATA%\MHURCollector\data` and temporary inputs in `%LOCALAPPDATA%\MHURCollector\cache`. Keep both private. See [history and recovery](docs/history.md) for earlier installations, other platforms, expiry, setup checks and match interpretation.

## Development

See the [automated checks](docs/testing.md) for synthetic coverage and the limits of offline verification.

```powershell
hatch run test
hatch run check
hatch run pre-commit run --all-files
```
