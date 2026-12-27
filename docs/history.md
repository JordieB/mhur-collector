Use a separate local alias for each account. Run these commands in the activated Hatch environment described in the [README](../README.md#installation). Choose a nickname like `p1` with up to 32 ASCII letters, digits, underscores or hyphens. Avoid real names and game IDs.

## Try four synthetic matches

With Hatch and CPython 3.14 installed, run the example from the checkout. It creates a temporary database, imports synthetic packets twice, removes the temporary inputs and reads the result from another process. Closing the example removes the temporary database. It never opens a game or adapter.

```powershell

hatch run python -B tests/test_example.py

```

Expect four completed matches, three own cards, two positive matches, one negative and one unknown. The resolved appearance rate is 2/3 and coverage is 3/4.

## Start a session

Use the [recording prerequisites](../README.md#requirements) on Windows. Only start with permission to observe the local game's UDP traffic. Launch once in a foreground terminal before or during play. Keep it open as you play. You can leave the Leaderboard closed.

```powershell

mhur-collector start --profile p1 --accept-owned-udp

```

“Waiting” appears once while the watcher looks for your game and checks that only the game owns the connection. “Tracking started” or “Tracking resumed” means the watcher has opened the feed. A gap can lose an incomplete result. The watcher reconnects automatically and repeats the same warning at most once every 30 seconds during rapid retries. Each supported result is saved automatically during tracking. A repeated observation can update an existing match. Press Ctrl+C in the same window to stop. Wait for shutdown before changing accounts.

For troubleshooting, look in the local history folder at `watch-debug.log`. The watcher starts a fresh log after taking the writer lock and starts over at 1 MiB. The latest entries stay on disk after shutdown. They include local times, setup checks, connection changes and error categories. They omit names, IDs, paths, addresses, scores and packet data. Keep the file private. Tracking can continue if the log is unavailable.

The adapter uses the pinned executable and a host and port filter. Only inbound frames between agreeing ownership samples enter the decoder. It reassembles across contiguous in-memory batches. The native pipe rotates after 1,199 seconds or 256,000,000 bytes, whichever comes first. Each relaunch introduces a gap. The pipe reader buffers at most four million frame bytes at a time. Lost, interrupted and unverified traffic can leave missing results.

### Read session messages

The console and private log share a fresh random session code and local timestamps. Use the code to follow an invocation. Recording counts verified inbound frames. Processing counts matches the decoder could interpret. Persistence counts successful save or update operations. Repeated observations can change the same match. Check `history` for distinct matches.

The final totals show observed frames, retained inputs, parsed observations, committed submissions and recovered pending writes. With diagnostics off the retained count stays zero. An empty feed and an incomplete match can both leave history empty. Ctrl+C closes the feed without starting a new decode. Incomplete fragments in memory disappear. Sealed candidates remain available for recovery within their retention window.

If processing fails, check decoder compatibility. If persistence fails, check free disk space and permissions. Then run `reparse` with the same profile. The recovery and cleanup summaries go to standard error so standard output stays usable as JSON. Keep result output private.

## Review results

```powershell

mhur-collector history --profile p1 --text

mhur-collector detail 1 --profile p1 --text

mhur-collector history --profile p1 --phase last --category kos --text --from-utc 2026-01-01T00:00:00Z

```

Use an ID from `history` for `detail`. Add `--text` to see UTC instants and fractions, or omit it for JSON. `--from-utc` and `--until-utc` take UTC instants with a Z suffix and up to nine fractional digits. The default window is the whole profile. Use `--from-ns` inclusive and `--until-ns` exclusive for UTC epoch nanoseconds. The final message packet supplies event time. A null personal metric has a reason. Use the returned units and preserve the sign of the ranked change.

Only the tested eight-row ranked layout is eligible for Last Phase analysis. The four categories are Damage, K.O., Recovered and Rescued. Omit `--category` to combine them. One confirmed own card resolves a positive match. All selected outcomes must resolve without an own card to count a negative. Other eligible matches stay unknown. Unsupported layouts have unknown eligibility. Earlier phases are excluded.

Read `positive / resolved` as the known appearance rate and `resolved / eligible` as coverage. A JSON null rate or coverage means no denominator. A game with two owned cards contributes one positive match. Zero, repeated scores with changed references and unsupported card evidence can leave outcomes unknown. The database can represent an independently confirmed zero or no result. The decoder lacks that wire evidence.

## Recheck a private result

Use `--diagnostics` only when you consent to retaining result data. Keep the parent folder private. On Windows the diagnostics folder inherits its permissions. Use the same account, parent folder and alias throughout.

```powershell

mhur-collector start --profile p1 --accept-owned-udp --diagnostics

```

Wait for **Backup verified** before playing. Under the writer lock the collector copies SQLite and any prior debug log into a new `before-*` directory before upgrades, log reset and pending retries. A failed backup stops startup. Keep these snapshots private. They persist separately from the temporary results.

`health.json` in the cache shows the last update in Unix seconds, watcher state, verified inbound frames, results saved, successful history submissions and gaps. These are session counts. A repeated observation can update an existing match. A stale timestamp can signal an interrupted watch.

The collector keeps fully assembled game result candidates in that same folder, including ones the parser could not verify. They can contain other players’ data. Keep them local. The collector seals eligible input before interpretation. An interrupted parser can leave a pending prediction. Each sealed file includes fragment times, ownership samples and an installation check. No packet headers or unrelated messages enter these files.

Press Ctrl+C, wait for shutdown and run the following command within 24 hours to apply the current decoder.

```powershell

mhur-collector reparse --profile p1

```

The JSON lists completed observations, personal results and reasons for missing evidence. An abstention leaves history alone. Repeating a successful run can fill gaps in the same match. Check `history` for the merged results. An empty results list means no available records for the alias. Use the same alias throughout.

The 8 MiB limit reserves 1,536 bytes for status files. At capacity, a warning marks missed evidence and the collector still attempts normal history writes. Diagnostic watch and replay remove verified files after 24 hours. While stopped they can outlive that window. Treat an integrity or permission failure as a gap. Check access, available space and the original installation before trying again.

## Storage and recovery

Keep both folders private, outside Git, sync folders and recording archives. Windows uses `%LOCALAPPDATA%\MHURCollector\data` and `%LOCALAPPDATA%\MHURCollector\cache`. On macOS, look for `MHURCollector` under `~/Library/Application Support` and `~/Library/Caches`. Linux uses `MHURCollector` under `$XDG_DATA_HOME` and `$XDG_CACHE_HOME`, defaulting to `~/.local/share` and `~/.cache`.

If the previous `mhur-history` folder exists under LocalAppData on Windows or the home directory elsewhere, the collector keeps using that folder and its sibling `mhur-diagnostics`. If both installations exist, choose the old one explicitly using `--local`. This switch always selects the two earlier folder names under the supplied absolute private parent. Pass the same option to every command. Nothing migrates automatically.

The data directory contains `history.sqlite`, the writer lock, installation marker, private log, backups and pending writes. Use one writer at a time. Readers open an existing database read-only. The cache stores temporary results and session status. Stop collection and use the following to delete only verified result inputs for the selected alias. Status, other aliases, backups, history and pending records stay in place.

```powershell
mhur-collector clear-cache --profile p1
```

Only minimized completed observations enter the pending directory. By default the watcher keeps packet data in memory. By default pending payloads have a 1,048,576-byte cap and a 24-hour retry window. Change these on writing commands with `--pending-bytes` and `--pending-seconds`. A smaller budget can pause collection after a storage fault. A shorter lifetime reduces the opportunity to recover missing writes.

```powershell

mhur-collector reparse --profile p1

```

Each writer retries its selected profile. Other profiles get an explicit final retry under their original aliases when expired. A successful durable commit makes its inputs disposable. If storage fails, stop the watch, free space outside the collector and run `reparse`. A failed final retry after expiry reports a lost observation. Cleanup occurs when the writer runs. During downtime sealed results can outlive the window. Interrupted packet assembly lives only in memory. A crash before sealing can lose that result.

Use the same Windows account and permission level as the watcher. Pass the same `--local` parent if you set one. Only if you ran the watcher as administrator, open a trusted administrator terminal for the read. Keep the folder private.

If a storage check fails, Windows may have blocked verification of the file’s links. Check the account and folder first. Leave links and permissions in place.

Readers show committed matches even during collection. They skip the queue and writer lock. SQLite manages its own locks and can create coordination files for databases in WAL mode. If the database is busy, wait for the current transaction to finish. For an unreadable database, check access and the collector version. Keep the database and its companion files together.

If history is empty, check the selected profile, time bounds, scope gaps and decoder abstentions. A process exit alone cannot prove completion. Leave unexpected files, storage links and invalid pending records alone for inspection. Verify the current local account before resuming after a contributor conflict.

Synthetic and mock checks cover the local workflow. Windows operation, unopened real sessions and unseen card attribution still need independent verification.
