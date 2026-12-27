#!/usr/bin/env python3
"""gpu-lease: share the server's GPUs between apps by short, renewed leases. Python stdlib only.

    gpu_lease.py init                      # on the host, once: record GPU index <-> UUID
    gpu_lease.py acquire --holder X --mib N [--gpus 1,2] [--ttl S] [--wait S] [--json]
    gpu_lease.py renew LEASE_ID [--ttl S] [--loaded]
    gpu_lease.py release LEASE_ID | --holder X
    gpu_lease.py reserve --gpus 1,2 --holder opentranscribe [--ttl S] [--wait S]
    gpu_lease.py unreserve --gpus 1,2 --holder opentranscribe [--force]
    gpu_lease.py status [--json]

`acquire` prints `<gpu> <lease_id> <uuid> <local_index>`: the host GPU index, the lease, the
GPU's UUID (use it for CUDA_VISIBLE_DEVICES or `docker run --gpus device=`) and the index
nvidia-smi gives it where the tool ran.

A GPU fits when its free memory (nvidia-smi) minus the leases granted on it but not yet loaded
is at least --mib. A lease counts as "not yet loaded" until its holder renews it with --loaded,
or for --settle seconds. State lives in GPU_LEASE_DIR (a local disk, never NFS: flock must
work); every change happens under one flock.

Exit codes: 0 ok, 1 error, 2 usage, 3 no room, 4 reserved by another holder, 5 lease not held,
6 reserved but other holders still hold leases on those GPUs.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from typing import Any

STATE_FILE = "leases.json"
GPUS_FILE = "gpus.json"
LOCK_FILE = "lease.lock"
VERSION = 1
FILE_MODE = 0o664
POLL_S = 2.0

EXIT_ERROR = 1
EXIT_NO_ROOM = 3
EXIT_RESERVED = 4
EXIT_NOT_HELD = 5
EXIT_STILL_HELD = 6


class LeaseError(Exception):
    exit_code = EXIT_ERROR


class NoRoom(LeaseError):
    exit_code = EXIT_NO_ROOM


class Reserved(LeaseError):
    exit_code = EXIT_RESERVED


class NotHeld(LeaseError):
    exit_code = EXIT_NOT_HELD


class StillHeld(LeaseError):
    exit_code = EXIT_STILL_HELD


def state_dir() -> str:
    """The folder every app of this server shares. There is no default: a guessed folder would be a
    second set of leases, and two apps would be promised the same memory."""
    directory = os.environ.get("GPU_LEASE_DIR")
    if not directory:
        raise LeaseError("set GPU_LEASE_DIR to the folder of this server's leases")
    return directory


def _write_json(path: str, data: Any) -> None:
    """Atomic: temp file in the same directory, then rename.

    Mode 664 so apps running as other users in the directory's group can still write (the
    directory is setgid, see init).
    """
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), FILE_MODE)
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def _read_json(path: str) -> Any:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as err:
        raise LeaseError(f"{path} is not valid JSON ({err}); fix or remove it by hand") from err


@contextlib.contextmanager
def locked(directory: str | None = None) -> Iterator[str]:
    """Hold the exclusive flock for one read-modify-write; the kernel drops it if we die."""
    directory = directory or state_dir()
    if not os.path.isdir(directory):
        raise LeaseError(
            f"state directory {directory} does not exist; run `gpu_lease.py init` on the host"
        )
    fd = os.open(os.path.join(directory, LOCK_FILE), os.O_RDWR | os.O_CREAT, FILE_MODE)
    if os.fstat(fd).st_uid == os.geteuid():
        os.fchmod(
            fd, FILE_MODE
        )  # the umask may have taken group write off a lock file we just created
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield directory
    finally:
        os.close(fd)


def _load_state(directory: str, now: float) -> dict[str, Any]:
    state = _read_json(os.path.join(directory, STATE_FILE)) or {
        "version": VERSION,
        "leases": {},
        "reservations": {},
    }
    if state.get("version") != VERSION:
        raise LeaseError(
            f"{STATE_FILE} has version {state.get('version')!r}, this tool speaks {VERSION}"
        )
    state["leases"] = {k: v for k, v in state["leases"].items() if v["expires_at"] > now}
    state["reservations"] = {
        k: v
        for k, v in state["reservations"].items()
        if v["expires_at"] is None or v["expires_at"] > now
    }
    return state


def _save_state(directory: str, state: dict[str, Any]) -> None:
    _write_json(os.path.join(directory, STATE_FILE), state)


def _smi_command() -> list[str]:
    return shlex.split(os.environ.get("GPU_LEASE_NVIDIA_SMI", "nvidia-smi"))


def query_gpus() -> list[dict[str, Any]]:
    """What nvidia-smi sees here: local index, UUID, total and free MiB, name."""
    cmd = [
        *_smi_command(),
        "--query-gpu=index,uuid,memory.total,memory.free,name",
        "--format=csv,noheader,nounits",
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError) as err:
        raise LeaseError(f"nvidia-smi failed: {err}") from err
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        index, uuid, total, free, name = (part.strip() for part in line.split(",", 4))
        rows.append(
            {
                "local_index": int(index),
                "uuid": uuid,
                "total_mib": int(total),
                "free_mib": int(free),
                "name": name,
            }
        )
    return rows


def _host_gpus(directory: str) -> dict[str, int]:
    """UUID -> host index, recorded by `init` on the host.

    A container that sees only some GPUs numbers them from 0, so the local index is never
    trusted as the host index.
    """
    data = _read_json(os.path.join(directory, GPUS_FILE))
    if not data:
        raise LeaseError(f"{directory}/{GPUS_FILE} is missing; run `gpu_lease.py init` on the host")
    return {gpu["uuid"]: gpu["index"] for gpu in data["gpus"]}


def visible_gpus(directory: str) -> dict[int, dict[str, Any]]:
    """Host index -> GPU row, for the GPUs visible where the tool runs."""
    mapping = _host_gpus(directory)
    result = {}
    for row in query_gpus():
        if row["uuid"] not in mapping:
            raise LeaseError(
                f"GPU {row['uuid']} is not in {GPUS_FILE}; run `gpu_lease.py init` on the host"
            )
        result[mapping[row["uuid"]]] = {**row, "gpu": mapping[row["uuid"]]}
    return result


def pending_mib(state: dict[str, Any], gpu: int, now: float) -> int:
    """Memory promised to leases on this GPU that nvidia-smi may not show yet."""
    return sum(
        lease["mib"]
        for lease in state["leases"].values()
        if lease["gpu"] == gpu
        and lease["loaded_at"] is None
        and now < lease["granted_at"] + lease["settle_s"]
    )


def _reserved_by_other(state: dict[str, Any], gpu: int, holder: str) -> str | None:
    res = state["reservations"].get(str(gpu))
    return res["holder"] if res and res["holder"] != holder else None


def _try_acquire(
    directory: str,
    holder: str,
    mib: int,
    gpus: list[int] | None,
    ttl: float,
    settle: float,
    in_order: bool,
) -> dict[str, Any]:
    now = time.time()
    state = _load_state(directory, now)
    seen = visible_gpus(directory)
    candidates = gpus if gpus is not None else sorted(seen)
    missing = [g for g in candidates if g not in seen]
    if missing:
        raise LeaseError(f"GPU {missing} is not visible here (visible: {sorted(seen)})")
    open_gpus = [g for g in candidates if not _reserved_by_other(state, g, holder)]
    if not open_gpus:
        owners = {g: state["reservations"][str(g)]["holder"] for g in candidates}
        raise Reserved(f"every candidate GPU is reserved: {owners}")
    room = {g: seen[g]["free_mib"] - pending_mib(state, g, now) for g in open_gpus}
    fits = [g for g in open_gpus if room[g] >= mib]
    if not fits:
        raise NoRoom(f"no GPU has {mib} MiB free (free after pending leases: {room})")
    gpu = fits[0] if in_order else max(fits, key=lambda g: (room[g], -open_gpus.index(g)))
    lease_id = "L" + secrets.token_hex(6)
    state["leases"][lease_id] = {
        "holder": holder,
        "gpu": gpu,
        "uuid": seen[gpu]["uuid"],
        "mib": mib,
        "granted_at": now,
        "expires_at": now + ttl,
        "ttl_s": ttl,
        "settle_s": settle,
        "loaded_at": None,
    }
    _save_state(directory, state)
    row = seen[gpu]
    return {
        "lease_id": lease_id,
        "gpu": gpu,
        "uuid": row["uuid"],
        "local_index": row["local_index"],
        "total_mib": row["total_mib"],
        "free_mib": room[gpu],
        "expires_at": now + ttl,
    }


def acquire(
    holder: str,
    mib: int,
    gpus: list[int] | None = None,
    ttl: float = 120,
    settle: float = 600,
    wait: float = 0,
    in_order: bool = False,
) -> dict[str, Any]:
    """Grant a lease on the candidate GPU with the most room (first that fits with in_order).

    With wait > 0, retry every few seconds until it fits or the time is up; the lock is not
    held between tries.
    """
    if mib <= 0 or ttl <= 0:
        raise LeaseError("--mib and --ttl must be positive")
    deadline = time.monotonic() + wait
    while True:
        try:
            with locked() as directory:
                return _try_acquire(directory, holder, mib, gpus, ttl, settle, in_order)
        except (NoRoom, Reserved):
            if time.monotonic() + POLL_S > deadline:
                raise
        time.sleep(POLL_S)


def renew(lease_id: str, ttl: float | None = None, loaded: bool = False) -> dict[str, Any]:
    """Extend a lease.

    Raises Reserved (and does not extend) when another holder reserved its GPU: the holder must
    finish its current step, unload and release.
    """
    with locked() as directory:
        now = time.time()
        state = _load_state(directory, now)
        lease = state["leases"].get(lease_id)
        if lease is None:
            raise NotHeld(f"lease {lease_id} is not held (expired or released); stop using the GPU")
        other = _reserved_by_other(state, lease["gpu"], lease["holder"])
        if loaded and lease["loaded_at"] is None:
            lease["loaded_at"] = now
        if other:
            _save_state(directory, state)
            raise Reserved(
                f"GPU {lease['gpu']} is reserved by {other}: unload and release lease {lease_id}"
            )
        lease["ttl_s"] = ttl or lease["ttl_s"]
        lease["expires_at"] = now + lease["ttl_s"]
        _save_state(directory, state)
        return {"lease_id": lease_id, **lease}


def release(lease_id: str | None = None, holder: str | None = None) -> list[str]:
    """Drop one lease, or every lease of a holder. Releasing what is not held is not an error."""
    with locked() as directory:
        state = _load_state(directory, time.time())
        gone = [
            k
            for k, v in state["leases"].items()
            if k == lease_id or (holder is not None and v["holder"] == holder)
        ]
        for key in gone:
            del state["leases"][key]
        _save_state(directory, state)
        return gone


def _foreign_leases(state: dict[str, Any], gpus: list[int], holder: str) -> list[dict[str, Any]]:
    return [
        {"lease_id": k, "holder": v["holder"], "gpu": v["gpu"], "mib": v["mib"]}
        for k, v in sorted(state["leases"].items())
        if v["gpu"] in gpus and v["holder"] != holder
    ]


def reserve(
    gpus: list[int], holder: str, ttl: float | None = None, wait: float = 0
) -> dict[str, Any]:
    """Reserve GPUs for one holder, all or nothing.

    From then on other holders get no new lease on them and their renewals answer Reserved.
    With wait, also wait until their leases are gone (released or expired).
    """
    with locked() as directory:
        now = time.time()
        state = _load_state(directory, now)
        known = set(_host_gpus(directory).values())
        unknown = [g for g in gpus if g not in known]
        if unknown:
            raise LeaseError(f"GPU {unknown} is not on this host")
        taken = {g: _reserved_by_other(state, g, holder) for g in gpus}
        taken = {g: h for g, h in taken.items() if h}
        if taken:
            raise Reserved(f"already reserved by another holder: {taken}")
        for gpu in gpus:
            state["reservations"][str(gpu)] = {
                "holder": holder,
                "since": now,
                "expires_at": now + ttl if ttl else None,
            }
        _save_state(directory, state)
        others = _foreign_leases(state, gpus, holder)
    deadline = time.monotonic() + wait
    while others and time.monotonic() + POLL_S <= deadline:
        time.sleep(POLL_S)
        with locked() as directory:
            others = _foreign_leases(_load_state(directory, time.time()), gpus, holder)
    if others:
        raise StillHeld(f"reserved {gpus} for {holder}, but other holders still hold: {others}")
    return {"gpus": gpus, "holder": holder, "still_held": []}


def unreserve(gpus: list[int], holder: str, force: bool = False) -> list[int]:
    with locked() as directory:
        state = _load_state(directory, time.time())
        freed = []
        for gpu in gpus:
            res = state["reservations"].get(str(gpu))
            if res is None:
                continue
            if res["holder"] != holder and not force:
                raise Reserved(
                    f"GPU {gpu} is reserved by {res['holder']}, not {holder} (use --force)"
                )
            del state["reservations"][str(gpu)]
            freed.append(gpu)
        _save_state(directory, state)
        return freed


def status() -> dict[str, Any]:
    with locked() as directory:
        now = time.time()
        state = _load_state(directory, now)
        _save_state(directory, state)
        try:
            seen = visible_gpus(directory)
            smi_error = None
        except LeaseError as err:
            seen, smi_error = {}, str(err)
        host = _read_json(os.path.join(directory, GPUS_FILE)) or {"gpus": []}
    gpus = []
    for info in sorted(host["gpus"], key=lambda g: g["index"]):
        index = info["index"]
        row = seen.get(index)
        pend = pending_mib(state, index, now)
        gpus.append(
            {
                "gpu": index,
                "name": info.get("name"),
                "total_mib": info.get("total_mib"),
                "free_mib": row["free_mib"] if row else None,
                "pending_mib": pend,
                "room_mib": row["free_mib"] - pend if row else None,
                "reserved_by": (state["reservations"].get(str(index)) or {}).get("holder"),
                "leases": [
                    {
                        "lease_id": k,
                        "holder": v["holder"],
                        "mib": v["mib"],
                        "loaded": v["loaded_at"] is not None,
                        "expires_in_s": round(v["expires_at"] - now),
                    }
                    for k, v in sorted(state["leases"].items())
                    if v["gpu"] == index
                ],
            }
        )
    return {"dir": directory, "now": now, "smi_error": smi_error, "gpus": gpus}


def init() -> dict[str, Any]:
    """Create the state directory and record host index <-> UUID.

    Run on the host, which sees every GPU with its real index. The directory is setgid and
    group-writable so containers running as another user in its group can take leases.
    """
    directory = state_dir()
    if not os.path.isdir(directory):
        os.makedirs(directory)
        os.chmod(directory, 0o2775)  # group-writable: shared with the apps' containers by design
    rows = query_gpus()
    data = {
        "version": VERSION,
        "gpus": [
            {
                "index": r["local_index"],
                "uuid": r["uuid"],
                "name": r["name"],
                "total_mib": r["total_mib"],
            }
            for r in rows
        ],
    }
    with locked(directory):
        _write_json(os.path.join(directory, GPUS_FILE), data)
        if _read_json(os.path.join(directory, STATE_FILE)) is None:
            _save_state(directory, {"version": VERSION, "leases": {}, "reservations": {}})
    return {"dir": directory, **data}


def _gpu_list(text: str) -> list[int]:
    try:
        return [int(part) for part in text.split(",") if part.strip()]
    except ValueError as err:
        raise argparse.ArgumentTypeError(f"expected GPU indexes like 1,2, got {text!r}") from err


def _print_status(data: dict[str, Any]) -> None:
    print(f"state: {data['dir']}")
    if data["smi_error"]:
        print(f"nvidia-smi: {data['smi_error']}")
    for gpu in data["gpus"]:
        free = "?" if gpu["free_mib"] is None else gpu["free_mib"]
        room = "?" if gpu["room_mib"] is None else gpu["room_mib"]
        reserved = f"  reserved by {gpu['reserved_by']}" if gpu["reserved_by"] else ""
        print(
            f"GPU {gpu['gpu']} {gpu['name']}: total {gpu['total_mib']} MiB, free {free}, "
            f"pending {gpu['pending_mib']}, room {room}{reserved}"
        )
        for lease in gpu["leases"]:
            state = "loaded" if lease["loaded"] else "loading"
            print(
                f"  {lease['lease_id']} {lease['holder']} {lease['mib']} MiB {state}, "
                f"expires in {lease['expires_in_s']} s"
            )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gpu_lease.py",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the state directory and record the GPUs (run on the host)")

    p = sub.add_parser("acquire", help="lease memory on one GPU")
    p.add_argument("--holder", required=True, help="who holds it, e.g. openaudio:gpu-worker")
    p.add_argument("--mib", type=int, required=True, help="peak memory the work needs, MiB")
    p.add_argument(
        "--gpus", type=_gpu_list, help="candidate host GPU indexes, e.g. 1,2 (default: all)"
    )
    p.add_argument(
        "--ttl", type=float, default=120, help="seconds until the lease lapses unless renewed (120)"
    )
    p.add_argument(
        "--settle", type=float, default=600, help="seconds the lease counts as not yet loaded (600)"
    )
    p.add_argument(
        "--wait", type=float, default=0, help="keep trying this many seconds when there is no room"
    )
    p.add_argument(
        "--in-order",
        action="store_true",
        help="first GPU in --gpus order that fits, not the most free",
    )
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("renew", help="extend a lease; --loaded once the model is in memory")
    p.add_argument("lease_id")
    p.add_argument("--ttl", type=float)
    p.add_argument("--loaded", action="store_true")

    p = sub.add_parser("release", help="drop a lease (or every lease of a holder)")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("lease_id", nargs="?")
    group.add_argument("--holder")

    p = sub.add_parser("reserve", help="keep GPUs for one holder only")
    p.add_argument("--gpus", type=_gpu_list, required=True)
    p.add_argument("--holder", required=True)
    p.add_argument(
        "--ttl", type=float, help="seconds until the reservation lapses (default: until unreserve)"
    )
    p.add_argument(
        "--wait", type=float, default=0, help="wait this many seconds for other holders to release"
    )

    p = sub.add_parser("unreserve", help="end a reservation")
    p.add_argument("--gpus", type=_gpu_list, required=True)
    p.add_argument("--holder", required=True)
    p.add_argument("--force", action="store_true", help="end another holder's reservation")

    p = sub.add_parser("status", help="GPUs, leases and reservations")
    p.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "init":
            data = init()
            print(
                f"gpu-lease: {data['dir']}: "
                + ", ".join(f"GPU {g['index']} {g['name']}" for g in data["gpus"])
            )
        elif args.cmd == "acquire":
            got = acquire(
                args.holder, args.mib, args.gpus, args.ttl, args.settle, args.wait, args.in_order
            )
            if args.json:
                print(json.dumps(got))
            else:
                print(f"{got['gpu']} {got['lease_id']} {got['uuid']} {got['local_index']}")
        elif args.cmd == "renew":
            renew(args.lease_id, args.ttl, args.loaded)
        elif args.cmd == "release":
            release(args.lease_id, args.holder)
        elif args.cmd == "reserve":
            reserve(args.gpus, args.holder, args.ttl, args.wait)
        elif args.cmd == "unreserve":
            unreserve(args.gpus, args.holder, args.force)
        elif args.cmd == "status":
            data = status()
            if args.json:
                print(json.dumps(data, indent=2))
            else:
                _print_status(data)
    except LeaseError as err:
        print(f"gpu-lease: {err}", file=sys.stderr)
        return err.exit_code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
