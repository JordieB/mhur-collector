All match commands default to profile `p1`. To use a different account, add the same `--profile` value to each match command. Run the collector commands in the activated Hatch environment described in the [README](../README.md#installation). Choose a nickname like `p1` with up to 32 ASCII letters, digits, underscores or hyphens. Avoid real names and game IDs.

## Try four synthetic matches

Run this development example from the checkout outside the play shell. Hatch installs the development tools on first use. It creates a temporary database, imports synthetic packets twice, removes the temporary inputs and reads the result from another process. Closing the example removes the temporary database. It never opens a game or adapter.

```powershell

hatch run python -B tests/test_example.py

```

Expect four completed matches, three own cards, two positive matches, one negative and one unknown. The resolved appearance rate is 2/3 and coverage is 3/4.

## Choose a network adapter

Open PowerShell in the checkout and enter the [play shell](../README.md#installation). Check `mhur-collector settings` before starting. Use the local Steam library root. The collector appends `steamapps\common\My Hero Ultra Rumble\HerovsGame\Binaries\Win64\MHUR.exe` and verifies the image and process start time on each ownership check. The settings file is `settings.json` in your data folder. The path appears in settings output, so keep it private.

Wi-Fi and Ethernet each require a single active physical adapter of the chosen type with one preferred private IPv4 address. Windows can rename the adapter. The default `auto` mode selects one device using exclusive game sockets. To replace a saved adapter choice while keeping your library, run `mhur-collector settings --adapter auto`. A socket bound to all addresses can match several adapters. If more than one qualifies, the collector waits. Stop with Ctrl+C, select Wi-Fi or Ethernet explicitly and restart. The collector opens one adapter and rechecks its index, GUID, IP and game ownership throughout the session.

## Start a session

Use the [recording prerequisites](../README.md#requirements) on Windows. Only start with permission to observe the local game's UDP traffic. Launch once in a foreground terminal before or during play. Keep it open as you play. You can leave the Leaderboard closed.

```powershell

mhur-collector start

```

"Waiting" appears when setup advice changes while the watcher looks for your game and checks that only the game owns the connection. "Tracking started" or "Tracking resumed" means the watcher has opened the feed. A gap can lose an incomplete result. The watcher reconnects automatically and repeats the same warning at most once every 30 seconds during rapid retries. Each supported result is saved automatically during tracking. A repeated observation can update an existing match. Press Ctrl+C in the same window to stop. Wait for shutdown before changing accounts.

For troubleshooting, look in the local history folder at `watch-debug.log`. The watcher starts a fresh log after taking the writer lock and starts over at 1 MiB. The latest entries stay on disk after shutdown. They include local times, setup checks, connection changes and error categories. They omit names, IDs, paths, addresses, scores and packet data. Keep the file private. Tracking can continue if the log is unavailable.

The adapter uses the pinned executable and a host and port filter. Only inbound frames between agreeing ownership samples enter the decoder. It reassembles across contiguous in-memory batches. The native pipe rotates after 1,199 seconds or 256,000,000 bytes, whichever comes first. Each relaunch introduces a gap. The pipe reader buffers at most four million frame bytes at a time. Lost, interrupted and unverified traffic can leave missing results.

### Read session messages

The console and private log share a fresh random session code and local timestamps. Use the code to follow an invocation. Recording counts verified inbound frames. Processing counts matches the decoder could interpret. Persistence counts successful save or update operations. Repeated observations can change the same match. Check `history` for distinct matches.

The final totals show observed frames, retained inputs, parsed observations, committed submissions and recovered pending writes. With diagnostics off the retained count stays zero. An empty feed and an incomplete match can both leave history empty. Ctrl+C closes the feed without starting a new decode. Incomplete fragments in memory disappear. Sealed candidates remain available for recovery within their retention window.

If processing fails, check decoder compatibility. If persistence fails, check free disk space and permissions. Then run `reparse` with the same profile. The recovery and cleanup summaries go to standard error so standard output stays usable as JSON. Keep result output private.

## Review results

```powershell

mhur-collector history
mhur-collector detail 1
mhur-collector history --json
mhur-collector detail 1 --json

```

Choose a match ID from `history`. Both readers use plain text by default. `history` shows key personal totals for each match. `detail` shows the available personal fields. A separate Last Phase section reports leaderboard card outcomes. Add `--json` for machine output with units and reasons. The final message packet supplies event time.

Net RP is the signed change after entry cost. A checked change, including zero or a loss, sets `is_rank` to true with `rank_basis` of `ranked_points_delta`. When the total cannot be checked, a recognized single-unit negative entry charge can independently establish ranked mode with `rank_basis` of `ranked_entry_cost`. Net RP remains unknown and the readers explain the failed checks. Placement, personal totals and card eligibility alone cannot establish mode. Older saved matches can lack the evidence needed to explain an unchecked total, and their mode stays unknown unless their Net RP was checked. Reparse can add evidence from retained results. An older collector version cannot write after this history schema upgrade.

Only the tested eight-row ranked layout is eligible for Last Phase analysis. The four categories are Damage, K.O., Recovered and Rescued. The default card summary combines them. One confirmed own card resolves a positive match. All selected outcomes must resolve without an own card to count a negative. Other eligible matches stay unknown. Unlinked results cannot establish card ownership. Unsupported layouts have unknown eligibility. Earlier phases are excluded.

Read `positive / resolved` as the known appearance rate and `resolved / eligible` as coverage. A JSON null rate or coverage means no denominator. A game with two owned cards contributes one positive match. Zero, repeated scores with changed references and unsupported card evidence can leave outcomes unknown. The database can represent an independently confirmed zero or no result. The decoder lacks that wire evidence.

## Recheck a private result

Use `--diagnostics` only when you consent to retaining result data. Keep the parent folder private. On Windows the diagnostics folder inherits its permissions. Use the same account, parent folder and alias throughout.

```powershell

mhur-collector start --diagnostics

```

Wait for **Backup verified** before playing. Under the writer lock the collector copies SQLite and any prior debug log into a new `before-*` directory before upgrades, log reset and pending retries. A failed backup stops startup. Keep these snapshots private. They persist separately from the temporary results.

`health.json` in the cache shows the last update in Unix seconds, watcher state, verified inbound frames, results saved, successful history submissions and gaps. These are session counts. A repeated observation can update an existing match. A stale timestamp can signal an interrupted watch.

The collector keeps fully assembled game result candidates in that same folder, including ones the parser could not verify. They can contain other players’ data. Keep them local. The collector seals eligible input before interpretation. An interrupted parser can leave a pending prediction. Each sealed file includes fragment times, ownership samples and an installation check. No packet headers or unrelated messages enter these files.

Press Ctrl+C, wait for shutdown and run the following command within 24 hours to apply the current decoder.

```powershell

mhur-collector reparse --profile p1

```

The JSON lists completed observations, personal results and reasons for missing evidence. An abstention leaves history alone. Repeating a successful run can fill gaps in the same match. Check `history` for the merged results. An empty results list means no available records for the alias. Use the same alias throughout.

The recovery cache has a 256 MiB total limit, including a 1,536-byte status reserve. An individual result stays below 8 MiB. Before admitting a new input, the collector removes the oldest eligible inputs until there is room. It keeps an active pending copy while publishing its prediction. If space remains unavailable, it warns and still attempts the normal history write. The 24-hour limit starts when the authenticated input was first created. Annotation, file timestamps and recovery do not extend it. An expired input is never parsed again. A failed deletion or invalid cache stops explicit recovery. Check access and free space before retrying.

## Resolve an error

Start with the first error. Read `stage` and `reason`. If setup fails before the first setup check, inspect storage first. The collector can reject unsafe storage before checking the game.

- If PowerShell cannot find the command, use `hatch run play:mhur-collector --help` from the checkout. For a usage error, ask for help on the command, for example `mhur-collector start --help`.
- A runtime, recorder or library error identifies a failed [prerequisite](../README.md#requirements). Check that component before restarting. Keep executable verification enabled.
- If the collector waits, check that the game is running and has an exclusive connection. Keep the existing scope checks in place.
- For a writer lock, press Ctrl+C in the tracking terminal and wait for shutdown. For SQLite contention, let the transaction finish.
- If two stores exist, use the [storage instructions](#storage-and-recovery). For a Git folder, link or shared file, stop writes and verify the original private location.
- If history, queue identity, cache verification or backup integrity fails, preserve the entire installation. Never regenerate an identity marker or overwrite a database to silence an error.
- For a full disk, free space outside the collector. Use `reparse` with the original profile to retry pending writes. Only sealed inputs can be parsed again. An input that stayed only in memory is gone after exit.

For an unexpected error, report the collector version, OS version, command name, stage, reason and session code. Omit aliases, arguments, paths, payloads, device details and private files. Review any excerpt before sharing.

## Storage and recovery

Keep both folders private, outside Git, sync folders and recording archives. Windows uses `%LOCALAPPDATA%\MHURCollector\data` and `%LOCALAPPDATA%\MHURCollector\cache`. On macOS, look for `MHURCollector` under `~/Library/Application Support` and `~/Library/Caches`. Linux uses `MHURCollector` under `$XDG_DATA_HOME` and `$XDG_CACHE_HOME`, defaulting to `~/.local/share` and `~/.cache`.

If the earlier `mhur-history` exists under LocalAppData on Windows or your home folder elsewhere, the collector keeps using that folder and its sibling `mhur-diagnostics`. If both stores exist or you previously chose a custom parent, set `MHUR_LEGACY_PARENT` to the absolute folder containing the existing `mhur-history`. For example, in PowerShell use `$env:MHUR_LEGACY_PARENT = (Get-Location).Path` only while in the original private parent. The setting applies to every command in that session. Use `Remove-Item Env:MHUR_LEGACY_PARENT` to return to automatic selection. The collector never combines or migrates stores.

The data directory contains `history.sqlite`, the writer lock, installation marker, private log, backups and pending writes. Use one writer at a time. Readers open an existing database read-only. The cache stores opted-in result inputs and session status. Stop collection and use the following to delete only verified result inputs for the selected alias. A launch sweep can also remove expired inputs for any alias. Status, unexpired inputs for other aliases, backups, history and pending records stay in place.

```powershell
mhur-collector clear-cache --profile p1
```

Only minimized completed observations enter the pending directory. By default the watcher keeps packet data in memory. By default pending payloads have a 1,048,576-byte cap and a 24-hour retry window. The writer pauses when pending writes approach capacity. Preserve the pending directory and installation marker together.

```powershell

mhur-collector reparse --profile p1

```

Each writer retries its selected profile. Other profiles get an explicit final retry under their original aliases when expired. A successful durable commit makes its inputs disposable. If storage fails, stop the watch, free space outside the collector and run `reparse`. A failed final retry after expiry reports a lost observation. The collector sweeps an existing cache at launch, before reparse and about every 30 seconds during an active watch, even while waiting without diagnostics. An idle reader sweeps only if it can take the writer lock without waiting. During downtime files can outlive 24 hours on disk, but expired inputs are excluded from reparse. A locked file stays counted while other verifiable expired files are removed. Explicit recovery and new cache admission stop until blocked cleanup succeeds. An ordinary watch retries without stopping result processing. Interrupted packet assembly lives only in memory. A crash before sealing can lose that result.

Status and settings updates use private same-volume temporary directories and close their files before replacement. Orderly exit and Ctrl+C remove this disposable work when the OS permits deletion. A blocked status stage prevents further status staging until cleanup succeeds. After a crash, a later writer removes only recognized, ordinary orphan staging under the writer lock. An unknown file, link or unverified directory is left for inspection. The durable pending outbox and history are separate from input expiry and cache cleanup.

Use the same Windows account and permission level as the watcher. Use the same legacy parent if you selected one. Only if you ran the watcher as administrator, open a trusted administrator terminal for the read. Keep the folder private.

If a storage check fails, Windows may have blocked verification of the file’s links. Check the account and folder first. Leave links and permissions in place.

Readers show committed matches even during collection. They skip the pending queue and can read while the writer lock is held. When idle, they may take that lock briefly to sweep the existing cache. SQLite manages its own locks and can create coordination files for databases in WAL mode. If the database is busy, wait for the current transaction to finish. For an unreadable database, check access and the collector version. Keep the database and its companion files together.

If history is empty, check the selected profile, scope gaps and decoder abstentions. A process exit alone cannot prove completion. Leave unexpected files, storage links and invalid pending records alone for inspection. Verify the current local account before resuming after a contributor conflict.

Synthetic and mock checks cover the local workflow. Windows operation, unopened real sessions and unseen card attribution still need independent verification.
