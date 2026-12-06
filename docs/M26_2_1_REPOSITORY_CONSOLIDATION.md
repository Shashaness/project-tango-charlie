# M26.2.1 repository consolidation

The distributed client-server architecture is the official development direction. The current network demonstration covers pilot locomotion, a shared Arrival catalog, authority and replicated state. Legacy standalone Arrival and sandbox remain available. Networked vehicles, shared inventory, persistent AI inhabitants and server restart recovery are future work.

## Repositories and checkpoints

The sole canonical repository is [project-tango-charlie](https://github.com/Shashaness/project-tango-charlie), with `main` tracking `origin/main`. The historical `project-tango-charlie-network` repository held the independently recoverable networking release. Its published branch tips are now reachable from canonical `main`, and its published tags are present in canonical history.

| Reference | Commit | Annotated tag object |
| --- | --- | --- |
| Original GitHub main and standalone checkpoint | `c5fe2b3848a6d1e2b6a11e518e10a5fa7b35de66` | |
| `m26.1-client-server-foundation` | `cba12a2bcec9fd2419cee25883c1c39745e1d1d9` | `d8eb3cee98d7c20e3352d509a11b9f8f8ecfc82a` |
| `m26.2-shared-world-registry` | `64adc976ff7c6251909599357a376b900e72c955` | `7f28c20f912513af07b9560e957a48da9283236b` |

The isolated checkout fast-forwarded from the original GitHub main to M26.2 after fetching both repositories. The M26.2 tree is `7bd960536ff83f07ae4a36c52b18a10cd4a2aec6`. All 49 tracked assets matched M26.1. Both networking tag objects match the published objects. The standalone checkpoint has a local `archive/pre-distributed-architecture` branch in the original local repository and the isolated checkout. The GitHub account was verified as `Shashaness`, and the isolated checkout uses the requested repository-local noreply author email. The historical `milestone-20.4` metadata remains in the recovery archives.

## Workspace preservation

The three full workspace archives, Git reference inventories, archive checksums and authored-file SHA-256 inventories are under `~/PTC-Backups/Pre-Consolidation-M26.2.1`. The networking archive contains the Git common directory with the linked milestone worktree metadata. The original archive contains the distinct original repository and both Arrival saves. The separate Desktop source-assets directory contains raw pilot, Jeep, hangar, crane, trolley and repair-station modeling files.

| Desktop checkout | Branch and revision at inventory | Working changes |
| --- | --- | --- |
| Project Tango Charlie | `main` at `e6afdb4c749d543dd56b0837b419fcd77c492dc5` | Pilot, vehicle assets and paths, scene manifests, engine changes, tests, SDK tools, documentation and saves |
| Project Tango Charlie Network | `feature/m26-distributed-world` at `cba12a2` | Edited repair-station runtime, alternate Blender source and default GLB |
| Project Tango Charlie Network M26.2 | `feature/m26.2-world-registry` at `64adc97` | Clean at inventory, linked to the networking repository |

The recovery inventories record staged, unstaged, untracked and ignored paths. The isolated release was built from M26.2 and includes the corrected pilot pair, a dedicated Run contact regression, the README and these reports. An integration Git bundle preserves the two imported tags and both branch checkpoints.

## Candidate verification

Python 3.14.10 ran from the existing networking virtual environment. Dependency validation, asset references and all four embedded SDK distributions passed. The catalog regenerated twice with the exact M26.2 projection SHA-256 `04e49bfb64123fae9c86f4f439403c9550b2f96c54f4e94e2e9aaf6ae131bf17`. Pilot collision dimensions come from controller constants and are independent of the render asset. Protocol 2, campaign schema 6 and runtime asset contract 1 remain in use.

Two graphical clients connected to one dedicated server and rendered each other's Run state. The server returned to 50 persistent objects after both clients disconnected. A separate OpenGL startup probe rendered 24 frames and shut down cleanly for the single-player launcher, standalone Arrival and standalone sandbox. Arrival used a disposable save. Those runs used the isolated release checkout. See the pilot report for the ground-contact correction and graphical evidence.

The pre-release backup also contains the separate raw source archive and checksum. A scratch restore recovered the original Git database and both saves with their recorded checksums, and recovered both standalone and networking milestone commits from the networking Git database.

The unapproved repair-station GLB fails the current environment GLB loader with `Unsupported glTF feature: textures`. Catalog generation therefore stops before it can calculate a compatibility fingerprint with that file. The local edits and alternate copies remain preserved in the networking checkout and archive.

The fresh M26.2 baseline passed 568 of 568 Python tests in 329.955 seconds. The edited-pilot candidate passed 567 of 568 in 326.324 seconds. Its only failure was the Run first-frame datum check. The candidate's graphical reconnect probe also passed. A client disconnected and rejoined while the second client stayed connected, and both rendered the edited Run again. The standard-library-only server reported zero rejected messages and returned to the 50 persistent objects after both exited.

## Final Run correction and local work

The pilot correction is limited to visual asset data. The corrected candidate regenerated the same catalog bytes on two passes, with no changes to controller constants, simulation rules or the runtime asset contract.

Of 147 original local Git status paths, 137 matched the recovered M26.2 candidate before its Run correction. Distinct engine and documentation variants, a prior Jeep Blender file, two screenshots and a local graphics test were retained in the original workspace archive. The edited pilot's source and runtime are separately preserved along with the corrected release pair. The incompatible repair-station work remains a separate authoring task.

The canonical environment is recreated at its final path with Python 3.14.10 and the same GLFW, PyOpenGL, NumPy, Pillow, tifffile and Ruff package versions used for validation. Recovery files and runtime evidence are stored under `~/PTC-Backups/Pre-Consolidation-M26.2.1`.

The final isolated release passed 569 of 569 Python tests in 313.246 seconds, including the new 240 Hz Run check. The canonical working directory was set up from an independent checkout, with the previous original working directory retained intact under the recovery `workspaces` directory. The two campaign saves and all restored raw modeling files matched their preserved SHA-256 values. The original terrain data was carried forward as ignored local content.

The canonical checkout uses `main` tracking `origin/main`. The optional `network-archive` remote was retained for historical comparisons. Current reproduction commands use the canonical workspace's own `.venv`.

Canonical runtime verification passed with the recreated local environment. The dedicated server ran at 127.0.0.1 port 7766 with site packages disabled. Two independent OpenGL clients saw local and remote Run, and one rejoined while its peer stayed connected. Server shutdown reported 50 persistent records and zero rejected messages. The single-player launcher, standalone Arrival and standalone sandbox rendered and shut down cleanly. The restored campaign save checksums still matched after these checks.
