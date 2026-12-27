"""Tests for gpu_lease.py with a fake nvidia-smi. Stdlib only: python3 -I test_gpu_lease.py -v"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gpu_lease

TOOL = Path(__file__).resolve().parent / "gpu_lease.py"

FAKE_SMI = """
import json, os, sys
rows = json.load(open(os.environ["FAKE_SMI_FILE"]))
if rows == "fail":
    sys.exit("NVIDIA-SMI has failed")
for r in rows:
    print(f"{r['index']}, {r['uuid']}, {r['total']}, {r['free']}, {r['name']}")
"""

HOST = [
    {"index": 0, "uuid": "GPU-aaaa", "total": 49140, "free": 17000, "name": "NVIDIA RTX A6000"},
    {
        "index": 1,
        "uuid": "GPU-bbbb",
        "total": 12288,
        "free": 9700,
        "name": "NVIDIA GeForce RTX 3080 Ti",
    },
    {"index": 2, "uuid": "GPU-cccc", "total": 49140, "free": 48500, "name": "NVIDIA RTX A6000"},
]


class LeaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state = root / "state"
        self.smi_rows = root / "smi.json"
        smi = root / "fake_smi.py"
        smi.write_text(FAKE_SMI, encoding="utf-8")
        self.env = {
            "GPU_LEASE_DIR": str(self.state),
            "GPU_LEASE_NVIDIA_SMI": f"{sys.executable} -I {smi}",
            "FAKE_SMI_FILE": str(self.smi_rows),
        }
        self.patch = mock.patch.dict(os.environ, self.env)
        self.patch.start()
        self.set_smi(HOST)
        gpu_lease.init()

    def tearDown(self) -> None:
        self.patch.stop()
        self.tmp.cleanup()

    def set_smi(self, rows: object) -> None:
        self.smi_rows.write_text(json.dumps(rows), encoding="utf-8")

    def cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(TOOL), *args],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, **self.env},
            timeout=60,
        )

    def test_init_records_host_indexes(self) -> None:
        data = json.loads((self.state / "gpus.json").read_text())
        self.assertEqual([g["uuid"] for g in data["gpus"]], ["GPU-aaaa", "GPU-bbbb", "GPU-cccc"])
        self.assertEqual(os.stat(self.state).st_mode & 0o7777, 0o2775)

    def test_acquire_takes_the_gpu_with_most_room(self) -> None:
        got = gpu_lease.acquire("openaudio", 8000, [1, 2])
        self.assertEqual((got["gpu"], got["uuid"]), (2, "GPU-cccc"))

    def test_in_order_takes_the_first_that_fits(self) -> None:
        self.assertEqual(gpu_lease.acquire("openaudio", 8000, [1, 2], in_order=True)["gpu"], 1)

    def test_pending_leases_count_against_free_memory(self) -> None:
        self.assertEqual(gpu_lease.acquire("a", 30000, [0, 2])["gpu"], 2)
        # nvidia-smi still says 48500 free on GPU 2, but 30000 of it is promised.
        with self.assertRaises(gpu_lease.NoRoom):
            gpu_lease.acquire("b", 20000, [2])
        self.assertEqual(gpu_lease.acquire("b", 18000, [0, 2])["gpu"], 2)  # 18500 room vs 17000
        self.assertEqual(gpu_lease.acquire("c", 15000, [0, 2])["gpu"], 0)  # GPU 2 now has 500

    def test_loaded_lease_is_no_longer_pending(self) -> None:
        lease = gpu_lease.acquire("a", 30000, [2])
        gpu_lease.renew(lease["lease_id"], loaded=True)
        self.set_smi([HOST[0], HOST[1], {**HOST[2], "free": 18500}])
        self.assertEqual(gpu_lease.acquire("b", 18000, [2])["gpu"], 2)
        with self.assertRaises(gpu_lease.NoRoom):
            gpu_lease.acquire("c", 1000, [2])

    def test_settle_time_ends_pending(self) -> None:
        gpu_lease.acquire("a", 40000, [2], settle=0.2)
        time.sleep(0.3)
        self.assertEqual(gpu_lease.acquire("b", 40000, [2])["gpu"], 2)

    def test_expired_leases_are_dropped(self) -> None:
        lease = gpu_lease.acquire("a", 40000, [2], ttl=0.2)
        time.sleep(0.3)
        self.assertEqual(gpu_lease.status()["gpus"][2]["leases"], [])
        with self.assertRaises(gpu_lease.NotHeld):
            gpu_lease.renew(lease["lease_id"])

    def test_release_is_idempotent_and_by_holder(self) -> None:
        one = gpu_lease.acquire("w", 1000, [2])
        gpu_lease.acquire("w", 1000, [2])
        gpu_lease.acquire("x", 1000, [2])
        self.assertEqual(gpu_lease.release(one["lease_id"]), [one["lease_id"]])
        self.assertEqual(gpu_lease.release(one["lease_id"]), [])
        self.assertEqual(len(gpu_lease.release(holder="w")), 1)
        self.assertEqual([le["holder"] for le in gpu_lease.status()["gpus"][2]["leases"]], ["x"])

    def test_reservation_excludes_other_holders(self) -> None:
        gpu_lease.reserve([1, 2], "opentranscribe")
        with self.assertRaises(gpu_lease.Reserved):
            gpu_lease.acquire("openspeakers", 2000, [1, 2])
        # Unreserved GPU 0 is still a candidate, so the answer is "no room" there, or a lease on it.
        self.assertEqual(gpu_lease.acquire("openspeakers", 2000, [0, 1, 2])["gpu"], 0)
        self.assertEqual(gpu_lease.acquire("opentranscribe", 8000, [1, 2])["gpu"], 2)

    def test_renew_on_reserved_gpu_tells_the_holder_to_leave(self) -> None:
        lease = gpu_lease.acquire("openspeakers", 4000, [1])
        with self.assertRaises(gpu_lease.StillHeld):
            gpu_lease.reserve([1, 2], "opentranscribe")
        with self.assertRaises(gpu_lease.Reserved):
            gpu_lease.renew(lease["lease_id"])
        gpu_lease.release(lease["lease_id"])
        self.assertEqual(gpu_lease.reserve([1, 2], "opentranscribe")["still_held"], [])

    def test_reserve_wait_returns_once_others_release(self) -> None:
        lease = gpu_lease.acquire("openaudio", 4000, [2])
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                str(TOOL),
                "reserve",
                "--gpus",
                "1,2",
                "--holder",
                "ot",
                "--wait",
                "30",
            ],
            env={**os.environ, **self.env},
        )
        time.sleep(1)
        gpu_lease.release(lease["lease_id"])
        self.assertEqual(proc.wait(timeout=30), 0)

    def test_reservation_is_exclusive(self) -> None:
        gpu_lease.reserve([2], "opentranscribe")
        with self.assertRaises(gpu_lease.Reserved):
            gpu_lease.reserve([1, 2], "hearth")
        self.assertNotIn("1", json.loads((self.state / "leases.json").read_text())["reservations"])
        with self.assertRaises(gpu_lease.Reserved):
            gpu_lease.unreserve([2], "hearth")
        self.assertEqual(gpu_lease.unreserve([2], "hearth", force=True), [2])

    def test_reservation_ttl_lapses(self) -> None:
        gpu_lease.reserve([2], "opentranscribe", ttl=0.2)
        time.sleep(0.3)
        self.assertEqual(gpu_lease.acquire("hearth", 1000, [2])["gpu"], 2)

    def test_container_with_some_gpus_maps_to_host_indexes(self) -> None:
        # A container given GPUs 1 and 2 sees them as 0 and 1.
        self.set_smi([{**HOST[1], "index": 0}, {**HOST[2], "index": 1}])
        got = gpu_lease.acquire("openaudio", 20000, [1, 2])
        self.assertEqual((got["gpu"], got["local_index"], got["uuid"]), (2, 1, "GPU-cccc"))
        with self.assertRaises(gpu_lease.LeaseError):
            gpu_lease.acquire("openaudio", 1000, [0])

    def test_cli_output_and_exit_codes(self) -> None:
        out = self.cli("acquire", "--holder", "w", "--mib", "1000", "--gpus", "1,2")
        self.assertEqual(out.returncode, 0, out.stderr)
        gpu, lease_id, uuid, local = out.stdout.split()
        self.assertEqual((gpu, uuid, local), ("2", "GPU-cccc", "2"))
        self.assertEqual(self.cli("renew", lease_id, "--loaded").returncode, 0)
        self.assertEqual(self.cli("acquire", "--holder", "w", "--mib", "60000").returncode, 3)
        self.assertEqual(self.cli("reserve", "--gpus", "2", "--holder", "ot").returncode, 6)
        self.assertEqual(self.cli("renew", lease_id).returncode, 4)
        self.assertEqual(
            self.cli("acquire", "--holder", "w", "--mib", "1", "--gpus", "2").returncode, 4
        )
        self.assertEqual(self.cli("release", lease_id).returncode, 0)
        self.assertEqual(self.cli("renew", lease_id).returncode, 5)
        self.assertEqual(self.cli("release", lease_id).returncode, 0)
        self.assertEqual(self.cli("acquire", "--holder", "w", "--mib", "x").returncode, 2)
        status = json.loads(self.cli("status", "--json").stdout)
        self.assertEqual(status["gpus"][2]["reserved_by"], "ot")
        self.assertIn("reserved by ot", self.cli("status").stdout)

    def test_acquire_wait_retries_until_room(self) -> None:
        lease = gpu_lease.acquire("a", 40000, [2])
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                str(TOOL),
                "acquire",
                "--holder",
                "b",
                "--mib",
                "40000",
                "--gpus",
                "2",
                "--wait",
                "30",
            ],
            env={**os.environ, **self.env},
            stdout=subprocess.PIPE,
            text=True,
        )
        time.sleep(1)
        gpu_lease.release(lease["lease_id"])
        out, _ = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(out.startswith("2 "))

    def test_concurrent_acquires_never_overcommit(self) -> None:
        # 48500 MiB free on GPU 2: exactly four 11000 MiB leases fit, whatever the interleaving.
        procs = [
            subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    str(TOOL),
                    "acquire",
                    "--holder",
                    f"w{i}",
                    "--mib",
                    "11000",
                    "--gpus",
                    "2",
                ],
                env={**os.environ, **self.env},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for i in range(10)
        ]
        codes = sorted(p.wait(timeout=60) for p in procs)
        for p in procs:
            p.communicate()
        self.assertEqual(codes, [0] * 4 + [3] * 6)
        leases = json.loads((self.state / "leases.json").read_text())["leases"]
        self.assertEqual(len(leases), 4)
        self.assertEqual(len({le["holder"] for le in leases.values()}), 4)

    def test_without_a_named_folder_nothing_is_leased(self) -> None:
        with (
            mock.patch.dict(os.environ, {"GPU_LEASE_DIR": ""}),
            self.assertRaisesRegex(gpu_lease.LeaseError, "set GPU_LEASE_DIR"),
        ):
            gpu_lease.acquire("a", 1000)

    def test_the_stored_format_is_the_one_every_copy_reads(self) -> None:
        # Another copy of the tool may run beside this one on the same folder.
        lease = gpu_lease.acquire("a", 1000, [2])
        stored = json.loads((self.state / "leases.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(stored), ["leases", "reservations", "version"])
        self.assertEqual(stored["version"], 1)
        self.assertEqual(
            sorted(stored["leases"][lease["lease_id"]]),
            [
                "expires_at",
                "gpu",
                "granted_at",
                "holder",
                "loaded_at",
                "mib",
                "settle_s",
                "ttl_s",
                "uuid",
            ],
        )

    def test_failures_are_errors_not_silent(self) -> None:
        self.set_smi("fail")
        with self.assertRaises(gpu_lease.LeaseError):
            gpu_lease.acquire("a", 1000)
        self.assertIn("nvidia-smi failed", gpu_lease.status()["smi_error"])
        (self.state / "gpus.json").unlink()
        self.set_smi(HOST)
        with self.assertRaisesRegex(gpu_lease.LeaseError, "run `gpu_lease.py init`"):
            gpu_lease.acquire("a", 1000)
        (self.state / "leases.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.cli("release", "--holder", "a").returncode, 1)

    def test_files_are_group_writable(self) -> None:
        gpu_lease.acquire("a", 1000)
        for name in ("leases.json", "gpus.json", "lease.lock"):
            mode = os.stat(self.state / name).st_mode & 0o777
            self.assertEqual(mode & 0o060, 0o060, name)


if __name__ == "__main__":
    unittest.main()
