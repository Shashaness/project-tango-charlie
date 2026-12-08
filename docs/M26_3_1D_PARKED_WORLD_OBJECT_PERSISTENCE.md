# M26.3.1D Parked world object persistence

Engineering accepted M26.3.1B and M26.3.1C for development. The owner passed all 12 combined graphical criteria. The final observer snapshot recorded Jeep revision 4569 at approximately (83.285, 0.5975, 4766.617), vacant with two closed driver grants. The reports record the acceptance. The available logs and snapshot were preserved in the Git-ignored `cache/m26-3-1bc-owner-walkthrough/` directory. [Station acceptance](M26_3_1B_FUNCTIONAL_STATIONS_AND_SIMULATION_AUTHORITY.md) · [Driving acceptance](M26_3_1C_NETWORKED_JEEP_OPERATION.md)

## Recovery contract and schema

The E.3 checkpoint manager owns the existing attached SQLite store. Database schema 2 adds one `objects` table keyed by stable world object ID. Each record has a policy identifier, policy schema version, compatibility fingerprint, approved placement JSON, and checkpoint generation. Store metadata retains the environment, world and accepted grounded-pilot compatibility scope. The object fingerprint covers the current authored layout and object definition, including the station and running gear. The wire stays at protocol v4 with the same schema and catalog contract.

The only enabled policy is `parked_ground_vehicle` version 1 for `hangar-jeep`. It records position, orientation, steering, and four settled suspension heights. Brake, support, wheel phase, linear and angular velocity, time, ordering, authority, occupancy and coupling are established from the safe initial runtime configuration. Restoration starts the Jeep vacant with epoch, sequence and tick zero and the parking brake engaged. There is no stored session, grant, or transient control state.

The coordinator upgrades version 1 transactionally in the existing startup transaction. It creates the object table and advances the SQLite schema version without changing character records, telemetry history or prior generation. A startup validation failure rolls back the migration. Unsupported database schema versions fail startup.

## Eligibility and scheduling

Vehicle publication continues to update L0 only. A successful station exit or parked disconnect can mark a changed, approved placement dirty. The policy requires the Jeep to be vacant, ungranted, ungrouped and free of quarantine. It reuses the C parking brake, speed, angular settling, inclination and wheel-support predicates. A headless clearance check tests the yaw-oriented chassis against supported Arrival coverage, authored obstacle proxies and the coordinator's configured pilot starts. No vehicle physics runs on the coordinator.

A completed release wakes the bounded housekeeping loop. The existing 60-second default handles periodic flush and retry. An orderly shutdown drains sessions and then flushes. The batch rechecks current eligibility, so occupied, moving, obstructed or quarantined states cannot replace the prior approved row. Pilot and vehicle changes share one transaction and one generation increment, and the existing historical metric cadence and AAA accounting remain in place.

## Startup and failures

Startup loads the authored registry and the last complete recovery generation before accepting gameplay peers. It validates identity, policy, policy version, compatibility, per-row generation and bounded placement fields. It then reconstructs a stationary candidate and verifies support and clearance. The accepted candidate replaces the authored transform in the same world object row. Pilot recovery validation uses the resulting world. Invalid object records are logged and use the safe authored placement. If that fallback fails its validation, the authored Jeep is quarantined. The bad record remains available for diagnosis until a later approved placement replaces it.

A write or generation conflict rolls back object records, character records and metadata together. Pending changes remain eligible for a later bounded retry. The recoverable loss window runs from an approved in-memory park until the transaction commits. A crash or immediate re-entry within that window can leave the previous parked generation as the restart point. A crash during driving cannot save a moving sample. Historical AAA grant closure after abrupt coordinator loss remains deferred. The restarted instance grants fresh authority through AAA.

## Graphical restart acceptance

Use the existing graphics and TLS dependencies from the repository root:

```sh
.venv/bin/python -m tools.run_jeep_walkthrough --restart
```

On the development machine, if the existing TLS dependencies are in the isolated runtime rather than the graphics environment, set `PYTHONPATH=/private/tmp/ptc-s71-offline.fzTKVY/runtime/lib/python3.14/site-packages` for the same command.

1. In phase 1, enter the Jeep, drive away from its authored spawn and park at a recognizable clear spot. Engage the parking brake and exit. Confirm `Parked checkpoint committed` in the coordinator log, then close both windows.
2. The launcher verifies the durable generation, shuts down the coordinator, restarts it against the same disposable store and opens two new windows. New scenario spawns move to opposite sides of the recovered Jeep if both are supported and clear. The usual walkthrough spawn pair is the fallback.
3. Compare the saved pose with `restart-snapshot.json` and both clients' applied revision logs. Confirm the same Jeep is vacant at the saved pose. Re-enter and drive it, then park and exit. Close both windows and review final grant accounting. Ctrl+C stops the loopback coordinator.

The phase 1 and phase 2 logs are stored separately in the private evidence directory printed by the launcher. The owner completed the D walkthrough and passed all 10 criteria.

## Owner-confirmed graphical restart acceptance

The owner verified initial entry and driving, a changed parked placement, parking brake engagement and safe exit. The coordinator committed generation 1 and restarted with the same recovery store. Both clients observed the saved Jeep at approximately (90.731, 0.5975, 4763.085). The restart snapshot recorded revision 0 with the driver station vacant and authority clear.

Authenticated re-entry and driving passed. The owner then parked and exited again. The restarted coordinator committed generation 3. After client shutdown, the final snapshot recorded revision 483 at approximately (75.633, 0.5975, 4754.522). The seat was vacant, the Jeep was unquarantined and both driver grants had one creation and one end. Graphical acceptance totals 22 of 22 across combined B/C and D.

The available phase logs, restart snapshot and final accounting snapshot were copied and checksum-verified in the Git-ignored `cache/m26-3-1d-owner-walkthrough/` directory.

## Verification

65 targeted checkpoint, station, replication, reconciliation and persistent database tests passed. Focused verification covers dirty batching, preservation of the previous committed object during motion, occupied and quarantined exclusions, grounded pilot compatibility, transactional migration and rollback, invalid and obstructed recovery, fresh authority, and replica convergence. The process test uses the real loopback coordinator with disposable credentials and recovery store. It commits a changed parked pose, accepts a later moving state, kills the coordinator with SIGKILL, and restarts. The process exited with status −9. Generation 1 restored the parked pose (83.77, 0.5975, 4751.358) after the coordinator had accepted a moving pose at (83.77, 0.5975, 4754.358). Two authenticated clients converged on the parked pose. The recovered Jeep is then boarded and parked again, and an orderly restart verifies the next saved placement.

## M26.3.2 review gate

The next coupled-object slice should introduce an explicit capability-specific assembly policy with stable member IDs, exact membership and anchor relationships, and one execution owner. It should validate complete group state and authority fencing with atomic replica application before proposing any durable coupled recovery. A later checkpoint policy must either validate and restore the complete supported assembly or follow a documented fallback for the whole group. Aircraft recovery, moving-vehicle handoff, production plausibility and high-latency qualification remain deferred. [Engineering TODO](PTC_ENGINEERING_TODO.md)
