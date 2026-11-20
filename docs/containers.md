# Containers: running third-party tests safely

bumpproof proposes a dependency fix, then runs the target project's own tests to see whether they still pass. Those tests are code someone else wrote, so `src/bumpproof/container.py` runs them in a fresh container with no network, a read-only file system and fixed limits. The container runs one command and is removed.

## Run it

Build the runner image once (Python 3.12 and pytest, pinned):

```bash
docker build -t bumpproof-runner:0.4.0 docker/
```

Run the tests of a folder and print how many tests had each outcome:

```bash
uv run python -m bumpproof.container path/to/repo
```

```
PASSED   2
SKIPPED  0
pytest exit code 0
```

The folder must be under a path your Docker engine can mount. With Colima that is your home folder by default, so a folder under `/tmp` fails with "bind source path does not exist". The exit code of the command is 0 only when pytest exits 0 and its report lists at least one passing test.

## How it works

`docker_command` builds the `docker run` command. These are the flags and what each one does:

| Flag | Effect |
|---|---|
| `--network none` | no network, unless you pass `network=True` |
| `--read-only`, `--tmpfs /tmp` | the root file system cannot be written; `/tmp` is a memory-backed folder |
| `--cap-drop ALL`, `--security-opt no-new-privileges` | no Linux capabilities, and no process can gain any |
| `--user 65534:65534` | runs as `nobody`, not root |
| `--memory 1g --memory-swap 1g` | 1 GB of memory and no swap, because swap equal to memory leaves none |
| `--cpus 2`, `--pids-limit 256` | two CPUs, and a cap on processes that stops a fork bomb |
| `--mount type=bind,...,readonly` | your repo appears at `/repo`, read-only |

A container on macOS is not a small machine with its own kernel. Docker runs a Linux virtual machine, and every container shares that VM's kernel, not the host's. On a Mac with Colima, `uname -sr` prints `Darwin 24.6.0` and `docker run bumpproof-runner:0.4.0 uname -sr` prints `Linux 6.8.0-64-generic`. The flags above limit what the code can do inside that shared kernel; they do not give it a kernel of its own.

`run_in_container` generates a name for each container (`bumpproof-<12 hex>`), runs the command with a timeout (600 s by default) and returns a `RunResult` with the exit code and both output streams. At the timeout it runs `docker kill <name>` and reports whether the kill worked, so a hung test does not leave a container running. A timeout gives `exit_code=None`.

Read the exit code with these cases in mind:

- 125: docker could not start the container. `run_in_container` raises `ContainerError`; the command never ran.
- 126: the command exists but cannot be run (for example, a file without execute permission).
- 127: the command was not found in the image.
- 137: the process was killed with SIGKILL, usually by the kernel because it ran out of the 1 GB of memory.
- 0 with an empty report: not a pass. A test can end the process with exit 0 before pytest prints anything. `main` returns 1 in that case and says so on stderr.

A comma in the repo path is refused with `ContainerError`. The `--mount` value is a comma-separated list, so a path like `/home/me/a,readonly=false` would add an option of the caller's choosing.

## Change it and test it

To add a limit, add the flag to `LIMITS`, `NO_PRIVILEGES` or `ISOLATION` in `container.py`, then update the expected command list in `test_docker_command_isolates_the_run`. That test compares the whole command, so a flag that disappears fails it. To change the image, edit `docker/Dockerfile`, bump the tag in `IMAGE`, and rebuild.

```bash
uv run pytest tests/unit/test_container.py tests/unit/test_container_run.py -m "not machine"   # fake docker, offline
uv run pytest tests/unit/test_container_run.py -m machine                                       # needs Docker and the image
```

The offline tests pass a `FakeDocker` function in place of `subprocess.run`, which keeps each command and returns a fixed result. The two machine tests run the real image: one checks that the container runs as uid 65534, has only the `lo` network, sees no host environment variable and cannot write to `/repo` or `/usr`.
