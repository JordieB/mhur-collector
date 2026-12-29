Use the [Hatch environment and checks](../README.md#development) from the checkout. These cases belong to the existing pytest suite. Each reference below gives a module under [tests](../tests) and a test function.

## Installed commands

| Behavior                                                                                                                    | Automated examples                                                                                                                                   |
| --------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Installed help outside the checkout, retired commands, profile and consent checks                                           | `test_installed_cli.py` • `test_console_script_away_from_checkout`, `test_consent_and_retired_interfaces`. `test_workflow.py` • `test_commands`      |
| `start` opens only a scoped feed and reconnects after loss                                                                  | `test_watch.py` • `test_scoped_pipe`, `test_idle_rotate_and_resume`                                                                                  |
| Automatic persistence with and without diagnostics, independent reads before interruption, cleanup blocked during recording | `test_foreground.py` • `test_read_while_recording`                                                                                                   |
| Empty, invalid and partial input, no spurious writes                                                                        | `test_foreground.py` • `test_empty_feed`, `test_stop_without_match`. `test_occurrence.py` • `test_reasons_and_partial_retransmit`                    |
| `history` lists saved matches by default with optional JSON and internal UTC boundary checks                                | `test_example.py` • `test_sql_and_cli_agree`. `test_player.py` • `test_human_view`, `test_exact_time`                                                |
| `detail` selects the right ID, field reasons and personal cards                                                             | `test_player.py` • `test_away_from_sources`. `test_reader.py` • `test_missing_empty_and_invalid`. `test_history.py` • `test_rating_missing_reasons`  |
| `reparse` verifies evidence, handles expiry and upgrades a saved observation without duplicate matches                      | `test_recheck.py` • `test_private_recheck_cli`, `test_expired_observation_still_yields_machine_output`, `test_repeated_seals_report_one_observation` |
| `clear-cache` respects ownership and preserves other profiles, backups, pending writes and saved data                       | `test_workflow.py` • `test_clear_selective`, `test_protected_copies_and_links`, `test_clear_without_installation`                                    |

## Recording settings and ranked evidence

- `test_settings.py` covers per-user defaults, persistence through separate installed processes, reset conflicts, malformed storage, atomic replacement failures and invalid Windows paths. `test_foreground.py` checks writer exclusion during recording.
- `test_adapters.py` checks physical interface types, explicit and automatic choices, ambiguity and waiting advice. `test_saved_selection_reaches_filter` exercises automatic selection on an Ethernet-only machine and saved preferences through `start`, simulated Windows metadata, ownership checks and the generated single-device filter. The feed stops before opening any device.
- `test_history.py` checks gains, losses, zero, missing values and rejected totals. `test_match_evidence.py` checks independent entry-charge proof, bounded failure reasons, persistence and separated text readers. `test_foreground.py` checks rank fields through automatic saves, installed readers and replay after interruption.

To check the installed player wheel from the checkout, use a fresh play environment outside the development shell. Expect help for six commands and a successful assertion that the development tools and synthetic helpers are absent.

```powershell
hatch run play:mhur-collector --help
hatch run play:python -c 'from importlib.util import find_spec; assert all(find_spec(name) is None for name in ("pytest", "mhur_collector.demo", "mhur_collector.match_export", "mhur_collector.imports"))'
```

## Persistence and recovery

| Behavior                                                                                                      | Automated examples                                                                                                                                              |
| ------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ctrl+C closes the feed and ends foreground parsing. Retained evidence survives and supports repeated recovery | `test_foreground.py` • `test_stop_in_parser_preserves_input`. `test_watch.py` • `test_interrupt_during_worker_setup`                                            |
| Stop during status and prediction publication leaves accurate counts and one replay answer per observation    | `test_foreground.py` • `test_stop_during_status_reports_actual_commit`. `test_recheck.py` • `test_interrupt_after_prediction_publish`                           |
| Failed parser or save, resumed pending writes, profile separation                                             | `test_foreground.py` • `test_private_fault`, `test_recovery_reports_separately`. `test_player.py` • `test_interrupted_adapter_retries_from_disk`                |
| Legacy and platform roots, isolated overrides, missing roots and repeat use                                   | `test_workflow.py` • `test_platforms`, `test_legacy_default`, `test_default_storage_keeps_data`, `test_missing_root`                                            |
| Read-only snapshots, writer exclusion, upgrades and rollback                                                  | `test_reader.py` • `test_active_and_closed_wal`. `test_diagnostics.py` • `test_lock_precedes_upgrade_and_log_reset`. `test_schema.py` • `test_upgrade_rollback` |
| Diagnostics backup, retention limits and integrity                                                            | `test_diagnostics.py` • `test_backup_before_reset`, `test_retention`, `test_pressure_separate_from_database`                                                    |
| Session IDs, stage counts, redaction, error handling and log safety                                           | `test_foreground.py` • `test_session_events`, `test_private_fault`, `test_log_failure_preserves_recording`. `test_watch.py` • `test_private_session_log`        |
| Decoder agreement, attribution and unsupported results                                                        | `test_occurrence.py` • `test_stream_and_retained_fragments_agree`. `test_report.py` • `test_independent_example`, `test_completion_without_supported_mode`      |

`test_storage_lifecycle.py` maps the bounded temporary storage contract.

- `test_oldest_evicted_for_total_budget`, `test_annotation_keeps_creation_time_and_pending_copy` and `test_reparse_selection_rechecks_expiry_after_sweep` cover eviction and original creation expiry.
- `test_idle_start_expires_cache_without_diagnostics`, `test_plain_start_retries_failed_cleanup_while_idle` and `test_clear_recovers_owned_status_work` cover startup and idle sweeps.
- `test_orphaned_disposable_directory_recovered_without_foreign_deletion`, `test_lookalike_status_work_survives`, `test_settings_stage_orphan_is_disposable`, `test_empty_clear_recovers_settings_stage_under_lock` and `test_clear_never_deletes_unauthenticated_expired_lookalike` cover crash recovery and isolation.
- `test_installed_reparse_sweeps_expired_input_and_crash_stage` covers installed synthetic recovery.
- `test_status_stage_failure_keeps_last_status_and_cleans_work` and `test_settings_stage_failure_keeps_settings_and_cleans_work` cover staging errors.
- `test_diagnostic_idle_cleanup_failure_retries_without_stopping` covers diagnostic watch continuity after a cleanup error.
- `test_locked_status_read_does_not_stop_update`, `test_locked_oldest_allows_next_eligible_eviction`, `test_locked_expired_does_not_strand_other_expired_inputs`, `test_locked_item_does_not_strand_other_expired_input` and `test_blocked_status_stage_does_not_exceed_reserve` cover sharing violations and bounded retry.

## Storage isolation and interruption messages

- `test_example.py` • `test_example_ignores_inherited_store` runs the standalone four-match example with another synthetic history selected in its environment. `test_simple_commands.py` • `test_storage_alias_override` checks explicit selection of an existing store.
- `test_simple_commands.py` • `test_foreign_part_guidance` checks safe refusal by diagnostic tracking, reparse and cleanup. `test_oversized_cache_work` checks that excessive work or status files survive with the right recovery message.
- `test_watch.py` • `test_stop_while_waiting` checks the recording stage on interruption before the first connection. `test_recorder_early_exit` checks the reason, session and next step. `test_status_transitions` checks warning cadence and reconnect behavior.

## Verification limits

The foreground tests inject scoped synthetic packets and interrupt the running command. Independent installed processes read the committed database while the feed stays open. Adapter tests use fake processes. Platform tests use isolated folders.

Native Windows process shutdown, Npcap operation, actual game compatibility and accuracy on unseen matches need independent verification. The automated suite performs no live recording.

## Command defaults and troubleshooting

- `test_foreground.py` • `test_bare_commands` covers the default alias across the five profile commands, the plain readers and opt-in JSON. `test_actionable_result_errors` distinguishes parsing and save failures.
- `test_simple_commands.py` • `test_public_flags`, `test_retired_flag_is_private`, `test_argument_classification` and `test_retired_start_flag_advice` check exact option sets and help without reflecting private input.
- `test_setup_locations`, `test_setup_storage_failures`, `test_preflight_files` and `test_storage_alias_override` cover existing stores, storage boundaries and reader errors. `test_bare_start_checks_dependencies` uses fake Windows prerequisites.
- `test_profile_message`, `test_cache_safety_advice`, `test_bad_status`, `test_disk_full_before_open` and `test_orphaned_diagnostics` check private failure messages and protected cache contents.
- `test_recording_repair`, `test_message_for_idle_game`, `test_recovery_messages` and `test_private_usage_and_fallback` check recording, recovery and safe reporting instructions.
