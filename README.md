# MHUR Collector

An unofficial local collector and offline parser for MHUR personal match results.

## Requirements

Use CPython 3.14.11 on Windows x64 for recording. The supported game installation and Wi-Fi adapter must match the configuration in `src/mhur_collector/durable_capture.py`. The recorder checks the pinned Wireshark dumpcap executable and requires Npcap. See [Wireshark](https://www.wireshark.org/) and [Npcap](https://npcap.com/) for installation and license information.

The project is licensed under [AGPL-3.0-only](LICENSE). Third-party software retains its own license terms.

## Installation

From the checkout, install the CLI into the Hatch environment with `hatch env create`. Run commands using `hatch run mhur-collector --help`, or activate that environment with `hatch shell` and use `mhur-collector` directly. The equivalent module entry point is `python -m mhur_collector`. The former root scripts have been retired.

## Offline use

Run these commands in the activated Hatch environment. The demo uses temporary synthetic input and returns exit code 2 because it contains no match result.

```powershell
mhur-collector --help
mhur-collector demo
mhur-collector doctor
```

Replay only a closed, trusted session with its matching ownership log. Results may be partial or withheld when evidence is incomplete.

```powershell
mhur-collector replay SOURCE --ownership OWNERSHIP --closed
```

## Continuous recording

This mode saves full-device traffic locally, including potentially unrelated private traffic. Start only after consenting to that retention. Stop from a second window using the displayed session name. The limit is 30 minutes.

```powershell
mhur-collector start --accept-private-raw
mhur-collector stop SESSION
```

Keep the raw capture, ownership log and exports private and outside the repository.

## Scoped recording

This separate mode filters on owned game sockets. Start only with permission to collect the scoped traffic. Create a file named `STOP` in the displayed session directory to request shutdown. The limit is 20 minutes or the storage cap. Scope changes can leave gaps.

```powershell
mhur-collector capture --authorized-game-session
```

Scoped segments have their own storage format and do not use the continuous session replay command. Live behavior remains unverified.

## Personal history

See [setup, commands and recovery](docs/history.md) to watch consecutive results and review experimental Last Phase awards. The caller-confirmed model remains available separately.

## Development

Hatch manages the local environment. Tests use synthetic inputs. Install and run the local hooks with the commands below.

```powershell
hatch run test
hatch run pre-commit install
hatch run pre-commit run --all-files
```

Do not publish captures, screenshots, ownership logs or real result exports.

## Project layout

- `src/mhur_collector/` contains the installable collector and CLI.
- `tests/` contains synthetic offline tests.
- `docs/` contains operational guidance.

Run `hatch run mhur-collector --help` for the installed CLI.
