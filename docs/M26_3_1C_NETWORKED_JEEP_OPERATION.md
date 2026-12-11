# M26.3.1C Networked Jeep operation and distributed physics

The existing Arrival Jeep, `hangar-jeep`, keeps its canonical world identity. Its current driver runs the existing `GroundVehicle` propulsion, steering, braking, terrain contact, collision, suspension and wheel updates at 120 Hz. Standalone and network driving use the same input-to-controller adapter, driving camera and vehicle model. The canonical station binding selects the driver. Observers apply render state to their existing Jeep instance and run no Jeep physics. Coupling, aircraft integration and vehicle restart recovery remain outside this milestone.

## Protocol v4 and authority

The compatibility descriptor uses `asset_contract: 2` and a new catalog digest for the running-gear and station projection. A v4 peer using the stationary v4 descriptor is rejected before gameplay admission. Authored layout and the accepted grounded-pilot persistence scope retain their existing identities.

| Message | Exact payload fields beyond `type` and `v` |
| --- | --- |
| `vehicle_update` | `world_instance`, `object_id`, `grant`, `epoch`, `avatar_id`, `state`. The avatar ID explicitly names the second required member. |
| `state` in a vehicle update or Jeep row | `sequence`, `tick`, `position`, `orientation`, `linear_velocity`, `angular_velocity`, `steering`, `wheel_spin`, `wheel_heights`, `parking_brake`, `supported`. |
| `vehicle_ack` | `world_instance`, `object_id`, `grant`, `epoch`, `sequence`, `tick`, `revision`. The canonical batch is queued first on the same stream. The client verifies that revision and both counters were already applied. |
| `changes` and `snapshot` | Existing atomic envelopes carry the Jeep and its reciprocal occupied-avatar row. Abnormal release batches the vacant Jeep and avatar removal. An unavailable Jeep carries `quarantined: true`. |

The physical state uses meters, XYZW unit quaternions, meters per second and radians per second. Steering is the controller's signed scalar in radians. Four wheel phases in radians and four vertical wheel-center offsets in meters use FL, FR, RL, RR order. Wheel articulation is reconstructed by the existing visual model. Both flags are booleans. The coordinator derives the avatar position and orientation from the authored DriverSeat and the accepted chassis pose. It derives the seated linear velocity from chassis translation plus angular motion at the seat offset. Independent pedestrian publication remains fenced throughout occupancy.

Each proposal goes through the existing TLS, ingress and live C1 authorization checks. The current character lease, driver capability, reciprocal occupancy, grant, epoch, world instance and both required identities must match. Both sequence and tick must strictly advance within the grant epoch. The coordinator prepares the entire batch and acknowledgment before changing either row, then synchronously commits them at one revision and enqueues replication. Routine successful publications update L0 only. Grant accounting and the existing fail-closed teardown remain durable.

The development plausibility gate validates finite, bounded fields, a unit quaternion, steering within π/2, wheel phases in [0, 2π), suspension heights within ±5 m, linear velocity components within ±40 m/s and angular components within ±12 rad/s. The chassis and seat must stay in Arrival coverage, with the root within 20 m of the projected floor and chassis up vector at least 0.5 along world up. These coarse bounds do not attest acceleration, swept vehicle collision, wheel forces or elapsed-time plausibility. Production qualification still needs an approved vehicle validation policy.

## Entry, exit and removal

Station anchors remain object-local and are transformed through the last accepted chassis pose. Entry still uses the standalone 2.4 m eye-to-door reach plus a grounded, clear pedestrian approach. Current parked eligibility requires the brake set, horizontal speed at most 0.25 m/s from the Jeep controller, vertical speed at most 0.4 m/s from the standalone exit check, and the existing 32° stable-support inclination. A 0.25 rad/s angular settling cap applies to network parking. The driver reports the existing wheel support predicate, and the coordinator independently checks at least three projected wheel centers against headless terrain using the authored radii and a 0.12 m allowance for projection and rest wheel offsets. This is a bounded support check.

The coordinator tests each paired door and exit anchor, limits changes in ground height using the existing pilot step limit, and checks the route for intervening solids. The final spot must have walkable support and a clear pilot capsule, including clearance from other walking avatars. The Jeep replaces its authored parked collision proxy with a conservative yaw-oriented chassis envelope at its current pose. If both exits fail, the original seat and grant stay active. Successful release restores walking with a fresh epoch without altering the accepted Jeep state.

Abnormal release fences the old grant, keeps the last pose and physics state and removes the session avatar. A Jeep that fails parked eligibility is quarantined from entry for the remainder of the world instance. A supported, parked Jeep stays available. Credentials and character leases remain mandatory for new drivers. There is no automatic moving-vehicle recovery or physics-owner handoff.

## Driver reconciliation and remote view

The driver seeds its controller from the canonical state when acquiring its grant. Predictions remain local until sent. The networking loop checks a latest-state slot at 20 Hz and allows one unacknowledged proposal. Exit waits for an outstanding acknowledgment before sending its expected vehicle revision. The actual network output rate can be lower depending on round-trip latency. A rejected publication or acknowledgment timeout closes the client connection, fences authority through the normal teardown and leaves the last accepted state canonical. There is no vehicle rewind/replay or automatic retry.

Observers interpolate chassis pose and suspension, steering and circular wheel phase on the server timeline using the existing bounded presentation history. The remote occupant uses the same interpolated DriverSeat transform. Changes in authority epoch snap presentation to the new binding. Late join starts from the snapshot, with the current chassis state and occupant pairing. The graphical client logs applied Jeep revisions and transforms for review.

## Two-client graphical walkthrough

From the repository root, use a Python environment with the existing graphical and TLS requirements. Start the loopback-only scenario with:

```sh
.venv/bin/python -m tools.run_jeep_walkthrough
```

On the development machine, the existing TLS packages may be in the isolated runtime environment. In that setup run:

```sh
PYTHONPATH=/private/tmp/ptc-s71-offline.fzTKVY/runtime/lib/python3.14/site-packages \
  .venv/bin/python -m tools.run_jeep_walkthrough
```

The launcher provisions two independent character credentials and a read-only observer credential, starts the coordinator on an ephemeral loopback port, and opens both clients. Use the client session labels and each log's connected avatar line to distinguish the two characters. It prints the private temporary evidence directory. Close both windows using Escape after the checklist. The launcher reads the final Jeep via a fresh observer snapshot, records grant accounting in `final-snapshot.json`, and leaves the coordinator running until Ctrl+C.

1. Both characters spawn facing the Jeep on opposite sides, 4 m apart near Arrival X=84, Z=4750. Confirm the initial applied Jeep revision agrees in both logs.
2. A presses Enter and B sees A seated. B presses Enter from the opposite door and sees the occupied-seat denial.
3. A releases the parking brake with P and uses W/S and A/D to drive out of the service garage. B checks chassis motion, steering, wheels, suspension and seated pose against the applied revision and transform lines in both logs. Space applies the service brake.
4. A stops, sets the parking brake, and presses Enter to exit. Confirm grounded placement and that the Jeep remains where A parked it.
5. B enters the same Jeep, drives while A observes, parks and exits. The isolated automated test covers replay from the previous driver after this handoff.
6. Both close their clients. Confirm the observer's final revision and pose equal the last parked Jeep, its authority and occupant are empty, and the accounting contains a grant creation and a grant end for each driver.

## Development verification

| Verification | Evidence |
| --- | --- |
| Network, station, pedestrian, AAA and runtime suites | 121 passed, including 16 station tests. Movement acceptance, strict counters and grant fencing, atomic membership, v4 compatibility rejection, changed-position and rotated handoff, late join, parked cleanup, moving quarantine, credential and principal revocation, and grounded-pilot recovery were exercised. |
| Standalone regressions | 65 passed across Jeep physics, ground operations, towing, pilot assets, player control and terrain compatibility. |
| Two authenticated clients | Real controller output was sent through the client bridge. Both replicas applied moving revision 4 at approximately (83.770, 0.5975, 4752.258), then braked revision 5 at (83.770, 0.5975, 4753.261), with the same occupied avatar in both. The coordinator acknowledgment matched each applied revision. Separate socket coverage verified the second character's grant, stale previous-driver denial, and retention after both disconnected. |
| Arrival compatibility | All 50 authored rows verified with the current Hangar. The v4 catalog digest is `68948c4be71407c4537251d98be37155a2bf3693af4c5d0753b08c8106b6120c`. The pedestrian recovery digest matches E.3. |
| Graphical startup | Both authenticated windows opened and applied Jeep revision 0 with the same pose and vacant seat. The owner subsequently completed the interactive two-driver walkthrough. All 12 criteria passed. |

## Owner-confirmed combined B/C acceptance

The owner completed the two-client interactive walkthrough and accepted all 12 criteria. Both clients observed the same Jeep, occupant, steering, wheel and suspension presentation. Exclusive seat denial passed. Both characters drove and transferred authority after parking at a changed location and exiting to walking control.

The final observer snapshot recorded revision 4569, a vacant and unquarantined Jeep at approximately (83.285, 0.5975, 4766.617), and two driver grants with one creation and one end each. Local copies of the available logs and snapshot are preserved in the Git-ignored `cache/m26-3-1bc-owner-walkthrough/` directory.


## M26.3.1D review gate

After C review, define an approved parked-vehicle checkpoint schema and eligibility, bind its scope to the correct world and authored contract, and use the existing bounded checkpoint startup and flush architecture. Restore an approved supported parked pose without active authority, occupancy, or moving-vehicle state. Qualify restart consistency, invalid checkpoint rejection and fresh authenticated re-entry. The deferred production backlog remains in the Engineering TODO.
