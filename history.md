Use a separate local alias for each account. Run these commands from the source directory. Choose a nickname like `p1` with up to 32 ASCII letters, digits, underscores or hyphens. Avoid real names and game IDs.

## Try four synthetic matches

With Hatch and CPython 3.14 installed, run the example from the checkout. It creates a temporary database, feeds synthetic packets through the isolated launcher twice, removes the temporary inputs and reads the result from another process. Closing the example removes the temporary database. It never opens a game or adapter.

```powershell
hatch run python -B test_example.py
```

Expect four completed matches, three own cards, two positive matches, one negative and one unknown. The resolved appearance rate is 2/3 and coverage is 3/4.

## Watch a session

Use the [recording prerequisites](README.md#requirements) on Windows. Only start with permission to observe the local game's UDP traffic. Launch once in a foreground terminal before or during play. Keep it open as you play. You can leave the Leaderboard closed.

```powershell
python -I -S -B launch.py watch --profile p1 --accept-owned-udp
```

“Waiting” appears once while the watcher looks for your game and checks that only the game owns the connection. “Tracking started” or “Tracking resumed” means the watcher has opened the feed. A gap can lose an incomplete result. The watcher reconnects automatically and repeats the same warning at most once every 30 seconds during rapid retries. A saved result can update an existing match. Press Ctrl+C in the same window to stop. Wait for shutdown before changing accounts.

For troubleshooting, look in the local history folder at `mhur-history/watch-debug.log` under `--local`. The watcher starts a fresh log after taking the writer lock and starts over at 1 MiB. The latest entries stay on disk after shutdown. They include local times, setup checks, connection changes and error categories. They omit names, IDs, paths, addresses, scores and packet data. Keep the file private. Tracking can continue if the log is unavailable.

The adapter uses the pinned executable and a host and port filter. Only inbound frames between agreeing ownership samples enter the decoder. It reassembles across contiguous in-memory batches. The native pipe rotates after 1,199 seconds or 256,000,000 bytes, whichever comes first. Each relaunch introduces a gap. The pipe reader buffers at most four million frame bytes at a time. Lost, interrupted and unverified traffic can leave missing results.

## Review results

```powershell
python -I -S -B launch.py history --profile p1 --text
python -I -S -B launch.py detail 1 --profile p1 --text
python -I -S -B launch.py summary --profile p1 --phase last --category kos --text --from-utc 2026-01-01T00:00:00Z
```

Use an ID from `history` for `detail`. Add `--text` to see UTC instants and fractions, or omit it for JSON. `--from-utc` and `--until-utc` take UTC instants with a Z suffix and up to nine fractional digits. The default window is the whole profile. Use `--from-ns` inclusive and `--until-ns` exclusive for UTC epoch nanoseconds. The final message packet supplies event time. A null personal metric has a reason. Use the returned units and preserve the sign of the ranked change.

Only the tested eight-row ranked layout is eligible for Last Phase analysis. The four categories are Damage, K.O., Recovered and Rescued. Omit `--category` to combine them. One confirmed own card resolves a positive match. All selected outcomes must resolve without an own card to count a negative. Other eligible matches stay unknown. Unsupported layouts have unknown eligibility. Earlier phases are excluded.

Read `positive / resolved` as the known appearance rate and `resolved / eligible` as coverage. A JSON null rate or coverage means no denominator. A game with two owned cards contributes one positive match. Zero, repeated scores with changed references and unsupported card evidence can leave outcomes unknown. The database can represent an independently confirmed zero or no result. The decoder lacks that wire evidence.

## Import closed inputs

Import only trusted personal recordings with the matching original ownership log. `SOURCE` can be a closed device PCAPNG or its validated projected journal. Originals stay in place.

```powershell
python -I -S -B launch.py import-history SOURCE --ownership OWNERSHIP --closed --profile p1
```

The import counts observations before deduplication. Raw, journal and watch inputs use the same final packet time, socket creation epoch, channel and sequence. An eight-second retry window treats nearby retransmissions on that stream as one occurrence. Distinct sequences can carry identical scores. A known profile conflict stops the import before sealing the conflicting observation. Check your alias before retrying. Evidence conflicts during commit leave a pending record. An opaque, one-way contributor proof binds an alias when the profile link is available. This is an experimental consistency check. Unlinked completions use the selected alias and show their uncertainty.

## Storage and recovery

The default parent is `%LOCALAPPDATA%` on Windows or the home directory elsewhere. Set `--local` to an existing absolute private parent on a local disk for every command if you need a separate location. Keep it outside source trees, synchronized folders and archives. The collector creates `mhur-history/history.sqlite`, a writer lock, a queue installation marker and `mhur-history/pending/`. Keep this directory private. It includes personal results and local fingerprints. Writers upgrade the schema transactionally. Read commands open an existing database read-only.

Only minimized completed observations enter the pending directory. The watcher retains packets in memory only. By default pending payloads have a 1,048,576-byte cap and a 24-hour retry window. Change these on writing commands with `--pending-bytes` and `--pending-seconds`. A smaller budget can pause collection after a storage fault. A shorter lifetime reduces the opportunity to recover missing writes.

```powershell
python -I -S -B launch.py retry --profile p1
```

Each writer retries its selected profile. Other profiles get an explicit final retry under their original aliases when expired. A successful durable commit makes its inputs disposable. If storage fails, stop the watch, free space outside the collector and run `retry`. A failed final retry after expiry reports a lost observation. Cleanup occurs when the writer runs. During downtime sealed results can outlive the window. Interrupted packet assembly lives only in memory. A crash before sealing can lose that result.

Use the same Windows account and permission level as the watcher. Pass the same `--local` parent if you set one. Only if you ran the watcher as administrator, open a trusted administrator terminal for the read. Keep the folder private.

In PowerShell, check the default location with `Test-Path -LiteralPath "$env:LOCALAPPDATA\mhur-history\history.sqlite" -PathType Leaf -ErrorAction Stop`. An access error leaves the file’s presence unknown, even if you also see `False`. If the check finishes without errors and returns `False`, check where you ran the watcher or import.

If a storage check fails, Windows may have blocked verification of the file’s links. Check the account and folder first. Leave links and permissions in place.

Readers show committed matches even during collection. They skip the queue and writer lock. SQLite manages its own locks and can create coordination files for databases in WAL mode. If the database is busy, wait for the current transaction to finish. For an unreadable database, check access and the collector version. Keep the database and its companion files together.

If history is empty, check the selected profile, time bounds, scope gaps and decoder abstentions. A process exit alone cannot prove completion. Leave unexpected files, storage links and invalid pending records alone for inspection. Verify the current local account before resuming after a contributor conflict.

Synthetic and mock checks cover the local workflow. Windows operation, unopened real sessions and unseen card attribution still need independent verification.
