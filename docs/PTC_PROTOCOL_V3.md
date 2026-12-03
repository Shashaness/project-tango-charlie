# PTC protocol v3

Protocol v3 adds origin-only motion acknowledgments, authoritative corrections and an ordered resume marker. Both endpoints require version 3 in the frame and compatibility descriptor. An incompatible frame receives `version_mismatch` when the channel can report it. The client and server must be upgraded together. Framing remains length-prefixed JSON over authenticated TLS 1.3 with the existing parser, queue, ingress and lifecycle limits. [Protocol implementation](../distributed/protocol.py)

## Wire contract

Every message includes `type` and `v: 3`. Existing message field sets, including client `update` and observer `state`, retain their structure. Fields in each new message are exact.

| Type | Direction | Additional fields |
|---|---|---|
| `motion_ack` | Coordinator → origin | `world_instance object_id epoch session sequence tick disposition accepted_sequence accepted_tick revision` |
| `motion_correction` | Coordinator → origin | `world_instance object_id epoch session sequence tick disposition accepted_sequence accepted_tick revision correction state` |
| `resume_motion` | Origin → coordinator | `world_instance object_id epoch session correction` |

The tuple of world instance, session, object and epoch is the wire binding for the transient grant. The coordinator associates the session with the underlying grant identifier and verifies it against AAA and lifecycle state. A token is valid only for the outstanding correction under that same live binding. Identifiers use the existing identifier rules. Revisions, sequences, ticks and epochs use the existing nonnegative safe-integer format.

An acknowledgment has disposition `accepted`, and the submitted and accepted sequence/tick pairs match. It is cumulative through that accepted sequence and carries the world revision at which the pose was committed. It contains no full pose. The coordinator stages one acknowledgment per peer and sends the latest after four accepted updates, on a heartbeat, or immediately for an accepted sleeping update.

A correction has disposition `rejected`. It contains the submitted sequence and tick, the last accepted sequence and tick, the last accepted pose's revision, and an opaque correction identifier. Its `state` uses the existing motion schema, including position, orientation, linear and angular velocity and clip. The sequence and tick in `state` must equal the accepted fields. A correction carries only the coordinator's accepted state. Grounded and contact flags have no authoritative source in this scope.

Corrections apply to motion proposals whose binding and ordering pass authorization checks and whose pose fails physical acceptance. Malformed messages, stale epoch or sequence, unauthorized targets and invalidated credentials or grants follow existing error paths. The server never returns another object's checkpoint.

## Ordering and recovery

An issued correction replaces an unsent cumulative acknowledgment. The coordinator uses the same ordered, byte-reserved queue as other consequential frames. Exhausting the queue closes the transport through the existing resource policy. A correction never uses an expendable queue. After issue, authorized poses that precede the matching resume marker on the same stream are discarded. They belong to the invalidated prediction and cause neither mutation nor a second correction.

The client validates the response binding, sequence, tick and accepted revision before restoration. It clears speculative samples and pending outbound state, restores the checkpoint, and sends the marker before subsequent movement on the same TLS stream. The marker retires the recovery barrier. The client retains increasing submitted sequence numbers across recovery and restarts its simulation tick at the accepted checkpoint. The marker grants no simulation time, epoch, authority or state acceptance. The first subsequent valid pose completes recovery. The coordinator applies the same physical envelope, sequence checks and lifecycle gates throughout. [Coordinator](../distributed/server.py) · [Client transport](../distributed/connection.py)

## Collision-authority layout

M26.S6.2 adds the headless collision digest and spawn points to the existing layout hash. Existing protocol v3 message schemas stay in use. A peer with an older v3 Arrival layout receives `world_mismatch`. A geometry rejection uses the existing correlated motion correction. Denial accounting identifies `invalid_collision`; the wire keeps the existing rejection disposition and checkpoint. [Headless collision](PTC_HEADLESS_COLLISION.md)
