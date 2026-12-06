# M26.S7.2 runtime persistence candidate

Engineering accepts M26.S7.2C.1E.3 for development. The candidate includes protocol v3, its certificate fixture correction, the E-02 recovery-generator correction and the E-03 terminal-accounting correction. It retains persistent SQLite identity and revocation-checkpoint connections.

The production-policy coordinator enables generation-validated C1 authorization by default. C2 grounded-pilot recovery can be enabled in memory with `--runtime-recovery`. C3 enables batched recovery records and bounded historical telemetry through `--checkpoint-store PATH`, using an explicitly approved, owner-only store. Use `--initialize-checkpoint-store` for a new file. The location and telemetry checkpoint intervals default to 60 seconds and can be configured separately. The startup transaction reads the recovery generation and locations consistently before admission.

L0 live state remains in memory. L1 checkpoints cover safe grounded-pilot locations. Durable L2 records and mandatory AAA accounting retain their transaction boundaries. The authorized client owns physics and inverse kinematics. The coordinator retains physical validation, canonical state, authority and synchronization. See the [persistence architecture](PTC_WORLD_STATE_AND_PERSISTENCE_ARCHITECTURE.md).

The accepted E.2 sustained evidence covers the runtime mechanisms carried forward into E.3. Before the owner halted sustained repetitions, E.3 passed all fourteen short rows and both five-minute rows on macOS and native Linux. Every client present at the final convergence check matched the canonical snapshot. The two interrupted thirty-minute repetitions remain in the engineering record. Exact run logs and infrastructure details are retained separately.

E-01 remains deferred. E-02 remains open for engineering disposition and restricted external qualification. E-03 retains corrective acceptance. M26.3.1 remains suspended. Development acceptance precedes any publication or external qualification decision.
