"""Deterministic reference rosbag2 definition and generator (P0-15, E03, design §14.3).

The bag is *defined* here and never committed as a binary. What is frozen is the
definition (storage id, topics, types, rates, counts, duration, start time, seed)
and a content digest over ``(topic, timestamp_ns, serialized CDR bytes)`` in
timestamp order. The digest does not depend on container or library metadata.

Only ``rosbags`` (optional ``compat`` dependency group) is required; no ROS install.

Usage::

    python -m kinevium_core.benchmark.reference_bag --out DIR
    python -m kinevium_core.benchmark.reference_bag --check tests/benchmark/benchmark_inputs.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import struct
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

DEFAULT_SEED: Final[int] = 20261221
START_TIME_NS: Final[int] = 1734796800 * 1_000_000_000
DURATION_S: Final[int] = 10
TYPESTORE_NAME: Final[str] = "ROS2_HUMBLE"
IMAGE_WIDTH: Final[int] = 64
IMAGE_HEIGHT: Final[int] = 48
SCAN_BEAMS: Final[int] = 360
FIXTURE_ID: Final[str] = "reference_bag"

#: (topic, message type, rate in Hz); message count = rate * DURATION_S.
TOPICS: Final[tuple[tuple[str, str, int], ...]] = (
    ("/scan", "sensor_msgs/msg/LaserScan", 10),
    ("/odom", "nav_msgs/msg/Odometry", 50),
    ("/tf", "tf2_msgs/msg/TFMessage", 100),
    ("/camera/image_raw", "sensor_msgs/msg/Image", 5),
)


def bag_definition(seed: int = DEFAULT_SEED, storage_id: str = "mcap") -> dict[str, Any]:
    """The frozen, library-independent definition of the reference bag."""
    return {
        "seed": seed,
        "storage_id": storage_id,
        "typestore": TYPESTORE_NAME,
        "start_time_ns": START_TIME_NS,
        "duration_s": DURATION_S,
        "image": {"width": IMAGE_WIDTH, "height": IMAGE_HEIGHT, "encoding": "rgb8"},
        "scan_beams": SCAN_BEAMS,
        "topics": [
            {
                "topic": topic,
                "type": msgtype,
                "rate_hz": rate,
                "message_count": rate * DURATION_S,
            }
            for topic, msgtype, rate in TOPICS
        ],
        "total_message_count": sum(rate * DURATION_S for _, _, rate in TOPICS),
        "digest_definition": (
            "sha256 over, for each message ordered by (timestamp_ns, topic): "
            "len(topic) as u32le, topic utf-8, timestamp_ns as u64le, len(cdr) as u32le, "
            "cdr bytes serialized with the named typestore."
        ),
    }


def rosbags_can_write() -> tuple[bool, str]:
    """Report whether the installed rosbags can write bags, and the storage it supports."""
    try:
        from rosbags.rosbag2 import StoragePlugin, Writer  # noqa: F401
        from rosbags.typesys import Stores, get_typestore  # noqa: F401
    except ImportError as exc:
        return False, f"rosbags unavailable: {exc}"
    plugins = {p.name for p in StoragePlugin}
    return True, "mcap" if "MCAP" in plugins else "sqlite3"


def _stamp(ns: int, ts: Any) -> Any:
    return ts.types["builtin_interfaces/msg/Time"](
        sec=ns // 1_000_000_000, nanosec=ns % 1_000_000_000
    )


def iter_messages(seed: int = DEFAULT_SEED) -> Iterator[tuple[str, str, int, bytes]]:
    """Yield ``(topic, msgtype, timestamp_ns, cdr_bytes)`` ordered by (timestamp, topic)."""
    import numpy as np
    from rosbags.typesys import Stores, get_typestore

    ts = get_typestore(getattr(Stores, TYPESTORE_NAME))
    t = ts.types
    f32 = np.float32
    f64 = np.float64

    def header(ns: int, frame: str) -> Any:
        return t["std_msgs/msg/Header"](stamp=_stamp(ns, ts), frame_id=frame)

    def vec3(rng: random.Random) -> Any:
        return t["geometry_msgs/msg/Vector3"](
            x=rng.uniform(-1, 1), y=rng.uniform(-1, 1), z=rng.uniform(-1, 1)
        )

    def make(topic: str, k: int, ns: int, rng: random.Random) -> Any:
        if topic == "/scan":
            ranges = np.array([rng.uniform(0.1, 12.0) for _ in range(SCAN_BEAMS)], dtype=f32)
            return t["sensor_msgs/msg/LaserScan"](
                header=header(ns, "laser"),
                angle_min=-3.14159,
                angle_max=3.14159,
                angle_increment=2 * 3.14159 / SCAN_BEAMS,
                time_increment=0.0,
                scan_time=0.1,
                range_min=0.1,
                range_max=12.0,
                ranges=ranges,
                intensities=np.array([rng.uniform(0, 100) for _ in range(SCAN_BEAMS)], dtype=f32),
            )
        if topic == "/odom":
            pose = t["geometry_msgs/msg/PoseWithCovariance"](
                pose=t["geometry_msgs/msg/Pose"](
                    position=t["geometry_msgs/msg/Point"](
                        x=0.02 * k, y=rng.uniform(-0.01, 0.01), z=0.0
                    ),
                    orientation=t["geometry_msgs/msg/Quaternion"](x=0.0, y=0.0, z=0.0, w=1.0),
                ),
                covariance=np.zeros(36, dtype=f64),
            )
            twist = t["geometry_msgs/msg/TwistWithCovariance"](
                twist=t["geometry_msgs/msg/Twist"](linear=vec3(rng), angular=vec3(rng)),
                covariance=np.zeros(36, dtype=f64),
            )
            return t["nav_msgs/msg/Odometry"](
                header=header(ns, "odom"), child_frame_id="base_link", pose=pose, twist=twist
            )
        if topic == "/tf":
            tf = t["geometry_msgs/msg/TransformStamped"](
                header=header(ns, "odom"),
                child_frame_id="base_link",
                transform=t["geometry_msgs/msg/Transform"](
                    translation=vec3(rng),
                    rotation=t["geometry_msgs/msg/Quaternion"](x=0.0, y=0.0, z=0.0, w=1.0),
                ),
            )
            return t["tf2_msgs/msg/TFMessage"](transforms=[tf])
        data = np.frombuffer(rng.randbytes(IMAGE_WIDTH * IMAGE_HEIGHT * 3), dtype=np.uint8)
        return t["sensor_msgs/msg/Image"](
            header=header(ns, "camera"),
            height=IMAGE_HEIGHT,
            width=IMAGE_WIDTH,
            encoding="rgb8",
            is_bigendian=0,
            step=IMAGE_WIDTH * 3,
            data=data,
        )

    pending: list[tuple[int, str, str]] = []
    for topic, msgtype, rate in TOPICS:
        for k in range(rate * DURATION_S):
            pending.append((START_TIME_NS + k * 1_000_000_000 // rate, topic, msgtype))
    pending.sort(key=lambda m: (m[0], m[1]))
    rngs = {
        topic: random.Random(seed + idx + 1)  # noqa: S311  (deterministic fixture data)
        for idx, (topic, _, _) in enumerate(TOPICS)
    }
    counters = {topic: 0 for topic, _, _ in TOPICS}
    for ns, topic, msgtype in pending:
        k = counters[topic]
        counters[topic] += 1
        msg = make(topic, k, ns, rngs[topic])
        yield topic, msgtype, ns, bytes(ts.serialize_cdr(msg, msgtype))


def content_digest(seed: int = DEFAULT_SEED) -> str:
    """sha256 over (topic, timestamp, CDR bytes), independent of container metadata."""
    h = hashlib.sha256()
    for topic, _, ns, data in iter_messages(seed):
        raw = topic.encode("utf-8")
        h.update(struct.pack("<I", len(raw)) + raw)
        h.update(struct.pack("<Q", ns))
        h.update(struct.pack("<I", len(data)) + data)
    return h.hexdigest()


def write_bag(out_dir: Path, seed: int = DEFAULT_SEED) -> str:
    """Write the reference bag to ``out_dir`` (must not exist); returns the storage id used."""
    from rosbags.rosbag2 import StoragePlugin, Writer
    from rosbags.typesys import Stores, get_typestore

    ok, storage = rosbags_can_write()
    if not ok:
        raise RuntimeError(storage)
    ts = get_typestore(getattr(Stores, TYPESTORE_NAME))
    plugin = StoragePlugin.MCAP if storage == "mcap" else StoragePlugin.SQLITE3
    with Writer(out_dir, version=9, storage_plugin=plugin) as writer:
        conns = {
            topic: writer.add_connection(topic, msgtype, typestore=ts)
            for topic, msgtype, _ in TOPICS
        }
        for topic, _, ns, data in iter_messages(seed):
            writer.write(conns[topic], ns, data)
    return storage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reference rosbag2 (P0-15, E03).")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--out", type=Path, help="Write the bag into this (new) directory.")
    parser.add_argument("--check", type=Path, help="Compare against a benchmark_inputs.json file.")
    args = parser.parse_args(argv)

    ok, storage = rosbags_can_write()
    if not ok:
        print(storage, file=sys.stderr)
        return 2
    frozen: dict[str, Any] | None = None
    seed = args.seed if args.seed is not None else DEFAULT_SEED
    if args.check is not None:
        frozen = json.loads(args.check.read_text(encoding="utf-8"))["fixtures"][FIXTURE_ID]
        if args.seed is None:
            seed = int(frozen["definition"]["seed"])
    digest = content_digest(seed)
    print(json.dumps({"seed": seed, "storage_id_available": storage, "content_sha256": digest}))
    if args.out is not None:
        print(f"wrote bag with storage {write_bag(args.out, seed)} to {args.out}")
    if frozen is not None:
        if digest != frozen["content_sha256"] or bag_definition(seed) != frozen["definition"]:
            print("MISMATCH against frozen reference bag", file=sys.stderr)
            return 1
        print("OK: matches frozen inputs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
