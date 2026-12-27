# gpu-lease

One file, Python stdlib only (3.9+), so apps can move between GPUs by load instead of fixed per-card splits.
A worker asks for memory, gets the candidate GPU with the most room, renews while it holds the model and
releases when it unloads. OpenTranscribe can reserve GPUs; everyone else then leaves them.

- Room = free memory from `nvidia-smi` minus leases granted but not yet loaded (a lease counts until its
  holder renews with `--loaded`, or for `--settle` seconds, default 600).
- State is `leases.json` and `gpus.json` in the folder `GPU_LEASE_DIR` names. There is no default: a guessed
  folder would be a second set of leases, and two apps would be promised the same memory. Every change is one
  read-modify-write under `flock` on `lease.lock`, so the folder must be on a local disk (flock over NFS is not
  reliable, `flock(2)`). Expired leases are dropped on every call.
- Apps share a card only when they use the same folder. Copies of this file in different places see one
  another's leases if they are given the same one.
- GPUs are matched by UUID; `gpus.json` maps UUID to host index, because a container that sees GPUs 1 and 2
  numbers them 0 and 1.

| Exit | Meaning | What the worker does |
| --- | --- | --- |
| 0 | done | |
| 1 | error (nvidia-smi failed, state unreadable, `init` not run) | log it, do not load |
| 2 | bad arguments | |
| 3 | no room on any candidate GPU | retry later (Celery `retry(countdown=30)`) or `--wait S` |
| 4 | reserved by another holder (acquire), or "leave this GPU" (renew) | finish the current chunk, unload, release |
| 5 | lease not held (expired or released) | stop using the GPU; acquire again |
| 6 | `reserve` done, but other holders still hold leases there | wait, or `reserve --wait S` |

## Commands

```bash
export GPU_LEASE_DIR=/srv/gpu-lease                       # any folder on a local disk, the same for every app
T=platform/gpu-lease/gpu_lease.py
$T init                                                   # host, once (and after a GPU change)
$T acquire --holder openaudio:gpu --mib 9000 --gpus 1,2   # -> "2 L3f9c0a1b2c4d GPU-... 1"
$T renew L3f9c0a1b2c4d --loaded                           # model is in memory; renew every ttl/3
$T release L3f9c0a1b2c4d                                  # idempotent
$T reserve --gpus 1,2 --holder opentranscribe --ttl 3600 --wait 300
$T unreserve --gpus 1,2 --holder opentranscribe
$T status            # or --json
```

`acquire` prints `<host gpu> <lease id> <uuid> <local index>`; `--json` adds `total_mib` and `free_mib`.
`--in-order` takes the first GPU of `--gpus` that fits instead of the one with most room.

## Adopting it in a Celery GPU worker (OpenSpeakers, OpenAudio)

1. **Mount** the tool and the state directory, and let the worker see every candidate GPU:

   ```yaml
   services:
     worker-gpu:
       environment:
         GPU_LEASE_DIR: /var/lib/gpu-lease
         CUDA_DEVICE_ORDER: PCI_BUS_ID        # CUDA numbers GPUs like nvidia-smi (default is fastest first)
       volumes:
         - ${GPU_LEASE_TOOL_DIR}:/opt/gpu-lease:ro           # this folder (platform/gpu-lease)
         - ${GPU_LEASE_STATE_DIR}:/var/lib/gpu-lease         # the directory, never a single file
       group_add: ["${GPU_LEASE_GID}"]        # group of the state dir (stat -c %g), if the worker is not uid 1000
       deploy:
         resources:
           reservations:
             devices: [{driver: nvidia, device_ids: ["1", "2"], capabilities: [gpu]}]
   ```

2. **Acquire before loading** a model onto a GPU, with the model's peak memory (weights, activations, CUDA
   context): `lease = gpu_lease.acquire("openaudio:gpu-worker", 9000, [1, 2], ttl=120)`. Load onto
   `torch.device(f"cuda:{lease['local_index']}")` (correct because of `CUDA_DEVICE_ORDER=PCI_BUS_ID`), or for a
   fresh subprocess set `CUDA_VISIBLE_DEVICES=lease["uuid"]`. Changing `CUDA_VISIBLE_DEVICES` after CUDA started
   in a process has no effect.
3. **Renew** from a background thread every `ttl / 3` seconds while the model is loaded, and once with
   `loaded=True` after loading finishes, so the memory is no longer counted twice.
4. **Release** when the idle timer unloads the model or the worker swaps models: unload, `torch.cuda.empty_cache()`,
   then `gpu_lease.release(lease_id)`. Also `release(holder=...)` at worker start, for leases a crashed run left.
   A worker that dies without releasing loses the lease after `ttl`; the memory it held stays visible to
   `nvidia-smi` until the process is gone, so nobody overcommits meanwhile.
5. **On "reserved"** (renew raises `Reserved`, exit 4): finish the current chunk, unload, release. The next
   task acquires again and gets another GPU, or `NoRoom` / `Reserved` and is retried by Celery
   (`self.retry(countdown=30)`). Never ignore it: the app that reserved the card has priority on it.

Python use (the tool is the module):

```python
import sys, threading

sys.path.insert(0, "/opt/gpu-lease")
import gpu_lease

lease = gpu_lease.acquire("openaudio:gpu-worker", mib=9000, gpus=[1, 2], ttl=120)
stop = threading.Event()


def heartbeat() -> None:
    while not stop.wait(40):
        try:
            gpu_lease.renew(lease["lease_id"])
        except (gpu_lease.Reserved, gpu_lease.NotHeld):
            request_unload()  # the worker's own "unload after this chunk" flag
            return


threading.Thread(target=heartbeat, daemon=True).start()
model = load(f"cuda:{lease['local_index']}")
gpu_lease.renew(lease["lease_id"], loaded=True)
# ... on idle or unload:
stop.set()
unload(model)
gpu_lease.release(lease["lease_id"])
```

OpenTranscribe: `reserve --gpus 1,2 --holder opentranscribe --ttl 3600 --wait 300` before a big run (repeat it
to extend), `unreserve` after. Its own leases still work on the reserved GPUs.

## Tests and why not an existing tool

`python3 -I platform/gpu-lease/test_gpu_lease.py -v`, also part of the unit tier (fake `nvidia-smi`; covers concurrent acquires from 10 processes, pending
memory, settle, expiry, reservations, a container that sees only some GPUs, CLI exit codes).

Checked 2026-12-21: [reslock](https://github.com/mo22/reslock) 0.12.5 is the closest match (one JSON state file
under a file lock, NVML cross-check). It needs click, portalocker, pydantic, rich and pynvml in every image, tracks
liveness by PID (every container needs `--pid=host`), has no renewable TTL or exclusive reservation, and has no
licence file. This tool keeps its pattern with TTL leases instead of PIDs. Sources: Python `fcntl.flock`,
`flock(2)`, NVIDIA Container Toolkit `NVIDIA_VISIBLE_DEVICES` / `NVIDIA_DRIVER_CAPABILITIES`
(docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/docker-specialized.html).
