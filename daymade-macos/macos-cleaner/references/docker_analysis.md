# Docker Deep Analysis

Detailed Docker analysis workflow referenced from `SKILL.md`. Use this when development-environment cleanup involves Docker images, containers, volumes, or build cache.

## Step 2A: Docker Deep Analysis

Phase 1 is metadata-only. The inventory commands below query existing daemon state. Do not run `docker run`, pull an image, or mount a volume in this phase. If metadata cannot establish a volume's value, stop and use the separately authorized inspection gate in Step 2C.

For container, image, or volume inspection, project only the fields needed for the decision. For example, `docker container inspect --format '{{.Id}} {{.State.Status}} {{.Image}}' <EXACT_CONTAINER_ID>` returns identity and runtime state. Keep raw environment, entrypoint, command, label, and volume option values out of logs and inventory artifacts because they can contain credentials. The default `docker ps` and verbose disk-usage table include command arguments.

Use agent team to analyze Docker resources in parallel for comprehensive coverage:

**Agent 1 — Images**:
```bash
# List all images
docker images --no-trunc --format "table {{.ID}}\t{{.Repository}}:{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}"

# Identify dangling images (no tag)
docker images -f "dangling=true" --format "{{.ID}}\t{{.Size}}\t{{.CreatedSince}}"

# For each image, check if any container references it
docker ps -a --filter "ancestor=<IMAGE_ID>" --format "{{.Names}}\t{{.Status}}"
```

**Agent 2 — Containers and Volumes**:
```bash
# All containers with status and writable size
docker ps -a --size --format "table {{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Size}}"

# Per-image and per-volume allocation, projected before display
(
  set -o pipefail
  docker system df --verbose --format json | jq -e '
    select(has("Images") and has("Volumes")) |
    {images: [(.Images // [])[] | {ID, Size, SharedSize, UniqueSize, Containers}],
     volumes: [(.Volumes // [])[] | {Name, Links, Size}]}'
)

# Identify dangling volumes
docker volume ls -f dangling=true

# For each volume, check which container uses it
docker ps -a --filter "volume=<VOLUME_NAME>" --format "{{.Names}}"
```

If the installed Docker CLI lacks verbose JSON output or the projection fails, use the summary and scoped observations. Record unavailable per-object sizes as unknown.

**Agent 3 — System Level**:
```bash
# Docker disk usage summary
docker system df

# Build cache
docker builder du

# Container logs size
for c in $(docker ps -a --format "{{.Names}}"); do
  echo "$c: $(docker inspect --format='{{.LogPath}}' $c | xargs ls -lh 2>/dev/null | awk '{print $5}')"
done
```

**Version Management Awareness**: Identify version-managed images (e.g., Supabase managed by CLI). A newer running version does not establish that an older image is disposable; apply Step 2C and the project's supported rollback policy. Pay attention to Docker Compose naming conventions (dash vs underscore).

### Physical-release reporting rules

Docker's numbers use different scopes. Do not copy an image's displayed `SIZE` into the plan as bytes guaranteed to return to the macOS Data volume.

- In the projected image usage, `UniqueSize` is the best upper bound for deleting the final reference to one image. `SharedSize` cannot be assigned to one deletion; it is released only when no remaining image references those layers. Multiple tags may point to the same image ID, so deleting one tag may release zero.
- Container `SIZE` is the writable layer estimate inside the Docker VM. Treat it as an upper bound until the exact container is removed.
- Local-volume `SIZE` is allocation inside the Docker VM. It is not proof that the host APFS volume will immediately gain the same amount.
- If shared-layer effects or runtime details prevent a defensible per-object number, write `unknown` or `upper bound: <value>` in the Phase-2 report. An honest unknown satisfies the contract; a false precise number does not.
- **A summed total needs a second method before it enters a plan.** Adding per-image `UniqueSize` values can miss shared layers and container references. Check the total against the applicable `docker system df` aggregate or the shared-layer graph built from `docker image inspect --format '{{json .RootFS.Layers}}'` over every candidate. Treat any disagreement as a stop.
- On OrbStack, report VM object release and host-volume free space separately; use Step 2B for image discovery and version-specific reclaim behavior.

### Exact-record BuildKit eviction

Use the installed Buildx version's help and the current
[prune](https://docs.docker.com/reference/cli/docker/buildx/prune/) and
[disk-usage](https://docs.docker.com/reference/cli/docker/buildx/du/) contracts.
Buildx supports ID equality filters; older engines or individual selectors may
behave differently. Do not infer support or absence from an empty filtered result.

1. Bind the Docker context/endpoint and selected builder. Inspect its complete
   read-only cache inventory, then compare the filtered view with known candidate
   IDs. Record each candidate's type, last use, reclaimability, sharing and relevant
   active-build references. Missing or ambiguous fields leave it report-only.
2. Select rebuildable records within the exact authorized scope. Preserve active
   work, unknown ownership and hot caches whose eviction is not authorized. A
   cache record shared with an image may release only metadata; do not credit its
   displayed size as host recovery. Recheck active consumers immediately before
   execution; daemon-side reclaimability does not establish business disposability.
3. Render one literal ID and builder per command. A supported scoped form is
   `docker buildx prune --builder <builder> --filter 'id=<cache-id>'`.
   Add only verified AND filters, such as `until=<approved-duration>` and
   `type=regular`. Inspect the same selector set with `buildx du` before mutation.
   Do not replace equality with a pattern, substitute an ID-generating shell
   expression, omit the builder, or fall back to broad prune when the view is
   empty or unsupported. Resolve placeholders before checking the plan. If
   `buildx du --verbose` shows child cache records referencing a candidate as
   `Parent`, pruning that parent ID alone silently reports `Total: 0B`; evict
   authorized child records before their parent (or stop and report the parent
   dependency rather than retrying the same ID).
4. Apply existing authorization to these exact objects and their rebuild cost;
   request only genuinely missing approval. The plan checker recognizes a narrow
   literal-ID form as object-scoped; that classification does not verify the live
   builder, grant deletion authority or prove that any record is reclaimable.
5. Read back selected-record absence, retained records and original service/build
   state. Report the engine's reclaimed amount separately from guest free space
   and host free-space change. Use the existing approved host-reclamation path
   when needed; do not restart services just to turn logical deletion into a
   physical-space claim.

The checker accepts the canonical `docker buildx prune` form with one literal
`--builder` and one `--filter id=...`; optional selectors are `until=...` and
`type=regular`, with `--force`/`-f` only after authorization. Other syntaxes retain
the broad/unknown classification rather than silently bypassing review. This
procedure does not enable image, container, volume or system prune.

## Step 2B: OrbStack-Specific Analysis

OrbStack users have additional considerations.

**Non-interactive SSH discovery.** Under the account that runs OrbStack, check `orb status` (try `~/.orbstack/bin/orb status` if `orb` is missing from `PATH`). If `docker` is missing from `PATH`, check `~/.orbstack/bin/docker` and `/Applications/OrbStack.app/Contents/MacOS/xbin/docker`. Verify the Docker context targets OrbStack before interpreting Docker results.

For suspected OrbStack log growth, measure `~/.orbstack/log/` separately.

**Discover image candidates before measuring.** `data.img` and `data.img.raw` can be regular files or aliases; a filename or configured `data_dir` does not prove which image the running VM uses. Run this read-only recipe on the target Mac with Python 3. It checks exact storage hints, keeps aliases visible, and reports distinct files by device/inode without scanning unrelated directories:

```python
import json
import stat
from pathlib import Path

scan_home = Path.home()
roots = [scan_home / ".orbstack/data",
         scan_home / "Library/Group Containers/HUAQ24HBR6.dev.orbstack/data"]
config = scan_home / ".orbstack/vmconfig.json"
try:
    config.lstat()
except FileNotFoundError:
    print("config unavailable: vmconfig.json absent")
else:
    doc = json.loads(config.read_text())
    if not isinstance(doc, dict):
        raise ValueError("vmconfig.json must be an object")
    if "data_dir" not in doc:
        print("config unavailable: data_dir absent")
    else:
        value = doc["data_dir"]
        if not isinstance(value, str) or not value.strip() or not Path(value).is_absolute():
            raise ValueError("data_dir must be a nonblank absolute path string")
        roots.append(Path(value))

images = {}
for root in roots:
    try:
        root.lstat()
    except FileNotFoundError:
        print(f"storage hint unavailable: {root}")
        continue
    directory = root.resolve(strict=True)
    if not directory.is_dir():
        raise ValueError(f"storage hint is not a directory: {root}")
    for name in ("data.img", "data.img.raw"):
        alias = root / name
        try:
            alias.lstat()
        except FileNotFoundError:
            continue
        resolved = alias.resolve(strict=True)
        info = resolved.stat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"image candidate is not a regular file: {alias}")
        item = images.setdefault((info.st_dev, info.st_ino), {
            "resolved": str(resolved), "device": info.st_dev, "inode": info.st_ino,
            "logical_bytes": info.st_size, "allocated_bytes": info.st_blocks * 512,
            "aliases": [], "runtime_adoption": "unknown"})
        if str(alias) not in item["aliases"]:
            item["aliases"].append(str(alias))
if not images:
    raise SystemExit("No image candidate found; discovery remains unresolved")
for item in images.values():
    print(json.dumps(item))
```

The group-container location is a storage hint, not a universal path. Missing optional configuration remains visible; malformed configuration, broken links, permission errors and nonregular candidates stop the recipe rather than imply an empty or healthy store. Inspect another exact location only when target-specific configuration or application evidence identifies it.

For each distinct resolved file, run `du -k '<resolved-image>'` and `df -k '<resolved-image>'` to bind its allocation to its host volume. Aliases of the same device/inode count once. Keep files on different volumes separate; external-volume allocation does not explain pressure on the internal Data volume. Sparse logical size is not physical allocation, and allocation is not reclaimable space. Retain unknown adoption until current runtime evidence binds the consumer; preserve conflicting images, do not pick the first match, start the VM, mount an image or delete a disk to resolve discovery.

**Relocated `data_dir` and legacy internal images.** When investigating a relocation, use `orb config get data_dir` (when supported) or `~/.orbstack/vmconfig.json` as storage hints and check for `data.img` and `swap.img` under `~/Library/Group Containers/HUAQ24HBR6.dev.orbstack/data/`. Use `lsof` or equivalent open-handle inspection to confirm by resolved device/inode that the running VM has the relocated image open on the external volume. Check each distinct internal file for live handles across processes. Treat a no-match result as zero references only when process visibility is sufficient and the probe returns its expected status without warnings. Preserve the files if the VM is stopped or adoption, file identity, or handle coverage is uncertain. Configuration and mtime alone cannot establish disposability.

Once external adoption is confirmed and a distinct legacy file has zero live references, verify the size and SHA-256 of any authorized external archive against the original before retiring it, or obtain explicit user confirmation to retire the exact file without an archive. Apply the skill's cleanup authorization gate in either case and recheck file identity and open handles immediately before removal.

**Post-cleanup: distinguish VM space from host release.** On observed OrbStack 2.2.4, deleting Docker objects freed space inside the VM before sparse-image blocks followed through automatic TRIM. Observe `du -k` on the resolved image and `df -k` on its host volume separately; do not promise an immediate or fixed-size release. The observed 2.2.4 Settings → Storage had no manual Reclaim control; do not substitute a Danger Zone reset or assume another version's controls. Do not restart OrbStack to force reclaim: it interrupts co-resident Docker work and requires separate authorization.

**Verifying which subdirectory drives real VM disk usage**: use the resolved image's allocation for the host-level observation. To see *which subdirectory inside the VM* is driving it (overlay2 vs volumes vs containers), a temporary container is required. That is not Phase-1 read-only: it creates and removes container state and could pull an image if written loosely. First list the exact command and obtain inspection-only approval. Resolve an already-present immutable full image ID, then use no network, no pull, a read-only root, and a read-only bind mount:

```bash
docker image ls --no-trunc
docker run --rm --name <INSPECTION_CONTAINER_NAME> \
  --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --entrypoint /bin/sh \
  --mount type=bind,src=/var/lib/docker,dst=/x,readonly \
  <LOCALLY_PRESENT_FULL_IMAGE_ID> -ec 'df -h /x && du -d 1 -h /x'
docker ps -a --filter "name=^/<INSPECTION_CONTAINER_NAME>$" --format '{{.ID}} {{.Status}}'
```

The final query must be empty. If no suitable image is already present, stop with analysis incomplete or submit a separate image-pull plan; never let this diagnostic command pull implicitly.

`/var/lib/docker` is inside the Docker Engine's own Linux VM (where `dockerd` runs on OrbStack), so this stays entirely within the VM — no macOS↔VM boundary to cross. It reports the real block device (typically `/dev/vdb1`) and real per-subdirectory sizes; verified to match a `--privileged --pid=host nsenter` approach byte-for-byte in testing, so prefer this unprivileged form. There's no verified reason to reach for `--privileged` for this check.

**BusyBox `du` uses `-d N`, not GNU's `--max-depth=N`** — the alpine image ships BusyBox coreutils, and the GNU-style flag errors with "unrecognized option: max-depth=1". `du -d 1` can double-count shared `overlay2` layers. Trust `df`'s Used column for the filesystem total; use `du -d 1` only for relative proportions between subdirectories.

## Step 2C: Double-Check Verification Protocol

Before deleting ANY Docker object, perform independent verification.

**On a machine with active development, the object list is live data.** `docker system df` and `docker images` can report different totals minutes apart if a build is running in the background (a CI job, another terminal's `docker compose build`, an IDE task). If time passed between the dry-run analysis and user confirmation, re-run the listing query fresh before executing — don't reuse the dry-run's cached list. A deletion plan built from a stale snapshot can delete an image that started being used since, or skip one that became eligible for a new user decision. Re-pulling costs one command.

**For Images**:
```bash
# Verify no container (running or stopped) references the image
docker ps -a --filter "ancestor=<IMAGE_ID>" --format "{{.Names}}\t{{.Status}}"

# If empty → eligible for an explicit user decision; exact command:
# docker image rm --no-prune <FULL_IMAGE_ID>
```

`docker rmi` is an alias for image removal, but its default behavior may also
delete untagged parent images. Use `--no-prune` when the authorized boundary is
one repository tag or one full image ID. For automated retention, do not treat
`docker ps --format '{{.Image}}'` as authoritative: it may return a short ID or a
tag that has moved. Enumerate container IDs and read each container's actual
`.Image` ImageID with `docker container inspect --format '{{.Image}}'`.

**For Containers**:

A stopped container may still be needed for restart or hold unique writable-layer
data. Resolve the existing authorization for the exact container/project, its
ownership, retained data and recovery path before `docker rm <CONTAINER_NAME>`.
Do not stop a running container or infer disposal permission from its state.

**For Volumes**:
```bash
# Verify no container mounts the volume
docker ps -a --filter "volume=<VOLUME_NAME>" --format "{{.Names}}"

# If empty → check if database volume (see below)
# Verify ownership, usefulness and existing deletion authorization before planning removal.
```

**Database Volume Red Flag Rule**: If volume name contains mysql, postgres, redis, mongo, or mariadb, content inspection is mandatory before any deletion proposal. This inspection creates a temporary container, so it happens only after the main skill's inspection-only authorization gate. Pin a trusted, locally present probe image by full ID, with a compatible `/bin/sh` and probe utilities (for example, BusyBox tools in Alpine). Verify `docker image inspect --format '{{len .Config.Volumes}}' <IMAGE_ID>` returns `0` to exclude image-declared mounts. Assign an exact temporary-container name and override the image entrypoint.

For each volume mount below, record the approved volume's name, driver, creation time and mountpoint via `docker volume inspect --format '{{.Name}} {{.Driver}} {{.CreatedAt}} {{.Mountpoint}}'`. Recheck those fields immediately before the mount and after the helper exits. `volume-nocopy` disables Docker's volume seeding, and `readonly` prevents helper writes. Docker can create a missing volume by name. If another writer can remove or replace a volume during these checks, coordinate an inspection window or keep that volume unresolved. A failed lookup, missing or changed identity field, or unsupported mount flag stops inspection of the affected volume.

```bash
docker run --rm --name <INSPECTION_CONTAINER_NAME> \
  --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --entrypoint /bin/sh \
  --mount type=volume,src=<VOLUME_NAME>,dst=/data,readonly,volume-nocopy \
  <LOCALLY_PRESENT_FULL_IMAGE_ID> -ec 'ls -la /data && du -d 1 -h /data && printf "scan-complete /data\n"'
docker ps -a --filter "name=^/<INSPECTION_CONTAINER_NAME>$" --format '{{.ID}} {{.Status}}'
```

Require Docker exit 0, a `scan-complete /data` line and an empty final helper query. Missing output, any command failure, missing local image, unexpected write requirement, or residual temporary container stops the investigation. Establish that the source copy can be retired before including it in an exact deletion plan. Use the main Skill's existing authorization check before execution. Inspection approval only covers inspection.

**This rule also applies to anonymous volumes with no name to match against.** A volume's opaque name and missing container references do not establish its value. PostgreSQL data directories (`pg_wal`, `global/pg_control`) can survive their containers. Inspect content under the same authorization gate before proposing deletion.

Classify data before creating a backup. Account for the container's writable layer and every mount in the authorized scope.

- **Rebuildable fixture or verified duplicate.** Verify the seed or the authoritative copy covers the useful data. Proceed through the exact deletion gate without making another backup.
- **Unique useful data.** Check that the intended destination, access, and dependencies are ready. Transfer the useful data through the supported import path and independently read it back at the destination before retiring its source. When transfer is deferred, identify the retained source or existing verified reconstruction inputs and record any pending import. Retire the old source only after its useful data is recovered or independently shown to be reconstructible.
- **Unknown value or ownership.** Keep the source while resolving the uncertainty. Make a temporary recovery copy only for a specific operation that needs it, then retire it when the recovery dependency is cleared.

Recheck the exact resources and their live references before disposal. If identity, usage, or recovery evidence changes, stop and reassess the affected resources.

Inspect every candidate rather than sampling and extrapolating, but keep the scope auditable: enumerate the exact approved volume names in the inspection plan and run one authorized read-only mount command per name. Do not discover a new population inside an execution loop.

```bash
docker run --rm --name <INSPECTION_CONTAINER_NAME> \
  --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --entrypoint /bin/sh \
  --mount type=volume,src=<EXACT_APPROVED_VOLUME_NAME>,dst=/data,readonly,volume-nocopy \
  <LOCALLY_PRESENT_FULL_IMAGE_ID> -euc '
    set -o pipefail
    for target in "$@"; do
      output_bytes=$(find "$target" -mindepth 1 -maxdepth 1 -print | wc -c)
      printf "scan-complete %s %d\n" "$target" "$output_bytes"
    done' probe /data
docker ps -a --filter "name=^/<INSPECTION_CONTAINER_NAME>$" --format '{{.ID}} {{.Status}}'
```

Require Docker exit 0, exactly one `scan-complete <path> <bytes>` line for each expected mount target, and an empty final helper query. A byte count of zero means the scan found no directory entries. Positive counts go to the full Database Volume Red Flag inspection above. Missing, duplicate or unexpected results leave the affected batch unresolved.

**Large cohorts of automated/CI anonymous dangling volumes (dozens to hundreds):** spawning one inspection container per volume does not scale, yet the database-volume safeguard and mount-isolation boundary still apply. Follow a two-step separation without weakening coverage:

1. **Separate named volumes from 64-hex anonymous dangling volumes first** using `docker volume ls -f dangling=true -q` and `docker volume inspect --format '{{.Name}} {{.CreatedAt}} {{len .Labels}}' <EXACT_ID>`. Keep named volumes and volumes with unclear provenance out of the bulk cohort for individual ownership review.
2. **Batch-inspect exact enumerated anonymous candidates via native read-only volume mounts** under the same inspection-only authorization and identity checks. Use the helper above with a bounded list of `--mount type=volume,src=<EXACT_ID>,dst=/vols/<EXACT_ID>,readonly,volume-nocopy` flags. Pass the same explicit `/vols/<EXACT_ID>` paths after `probe` to the shell loop. Require one result for every path and verify helper absence. **Any volume reported non-empty** stays out of bulk cleanup and enters the full individual Database Volume Red Flag inspection above. Only verified-empty anonymous IDs from the exact enumerated set can proceed to the main Skill's deletion authorization check for per-object `docker volume rm <EXACT_ID>` commands.

## Step 2D: Root-Cause Fix — Stop the Source, Not Just the Symptom

Everything above cleans up an existing backlog. When a Docker resource type keeps growing **across sessions** — not a one-time accumulation from unmanaged use, but the same category refilling every time you check — a cleanup pass alone is a symptom fix. It will be full again next week.

**The tell**: group images by repository (`docker images --format "{{.Repository}}" | sort | uniq -c | sort -rn`). A single repository with hundreds of tags and only one or two active containers is not organic accumulation — it's a build pipeline tagging a new image every run and never cleaning up the old ones. Common in CI/CD scripts, `docker compose build` steps in a dev-loop Makefile target, or any workflow baking a commit SHA or timestamp into the image tag.

**Diagnose the source:**
1. Confirm the pattern: does the tag naming look programmatic (commit hash, build ID, timestamp)? That's the signature of an automated build, not manual `docker build` runs.
2. Find what produces it: grep the project for the tag-naming pattern to locate the script, Makefile target, or CI config that builds that repository.
3. Check whether cleanup logic already exists nearby but was never wired in — a `down`/`stop` command that deliberately preserves images (e.g. to keep the last-known-good build) is correct by design; it just means retention belongs at the *build* step instead.
4. **Confirm this repository is only consumed locally** before proposing an automated fix. The production-side analysis above tells you where images are *produced*, not where they're *consumed* — if the pipeline pushes to a registry that other machines or a CI/CD cluster pull from, a local `docker ps -a` check is blind to those remote consumers, and an image judged eligible locally may still be in active use elsewhere. This approach fits locally-built, locally-consumed repositories (a dev-loop `local-uat`-style target is the common case); a registry-backed multi-host pipeline needs registry-side retention, a different mechanism than what follows.

**Separate preparation from activating unattended deletion.** Check the user's
existing authorization for the exact cleanup and recurring behavior first. Within
an authorized repair, prepare and validate a concrete report-only/dry-run change
before asking for any missing activation approval. Keep deletion disabled until
that approval exists; do not ask again when the same scope is already authorized.
An approved one-time cleanup alone does not authorize future unattended deletion.

**Once approved, this is still precision deletion — just automated and scoped to one repository:**
- Add retention logic that runs **after** the new build succeeds and any health check passes — never before. A failed new build shouldn't cost the last-known-good image.
- Preserve the project's explicit in-use and supported rollback set. When that policy uses recency, use **verified creation time** (`docker image inspect --format '{{.Created}}'`), not the human-readable `CreatedSince` string (imprecise, not sortable) or raw `docker image ls` ordering (not guaranteed time-sorted). **Caveat**: reproducible-build tooling (Bazel, Nix, some BuildKit configs) can pin `.Created` to a fixed value like `SOURCE_DATE_EPOCH` instead of the real build time, so a fresh image can sort as "older" than genuinely older ones. If the project's tooling does this, cross-check against the next bullet before trusting the sort.
- Before removing each candidate, resolve every running or stopped container to its actual ImageID and verify that none references the candidate. Re-run this check immediately before each deletion; a planning-time `ancestor` filter is not enough for a long-running retention loop.
- For image retention, keep one `docker image rm --no-prune <FULL_IMAGE_ID>` per verified-safe image scoped to one repository. Immediately before deletion, repeat the image identity checks: full ID, allowed repository tags only, no registry digests, and unchanged creation/tag metadata. Fail closed on any change. Exact-record BuildKit eviction is a separate cache procedure above; its filters do not establish image-retention eligibility.
- Give retention a machine-readable result and an explicit exit contract. Completed and dry-run return 0; partial returns nonzero while preserving the JSON list of completed removals and per-image failures; fatal inspection errors return nonzero. Validate configuration before the expensive build, expose a standalone retention retry target, and make post-build retention failure a warning rather than a reason to rebuild and repeat the same deletion loop.

**Mutation-test the gate's safe fixture.** Keep one canonical safe command and
prove that every safety-relevant mutation fails the full gate: remove
`--no-prune`, shorten or duplicate the image ID, add `--force` or combined short
flags such as `-ff`, replace the ID with a subshell, remove the target, or
abbreviate a state-writing long option. A known-good fixture that still encodes
the old unsafe command is not calibration; it is a regression lock.

**Then clean the existing backlog** using the Step 2C workflow — the backlog is one-time debt, the source fix stops new debt from accumulating. Fix the source first if practical, then clear the backlog.

## Bonus: Dockerfile Optimization Discoveries

During image analysis, if you discover oversized images, suggest multi-stage build optimization:

```dockerfile
# Full build environment in final image
FROM node:20
WORKDIR /app
COPY . .
RUN npm ci && npm run build
CMD ["node", "dist/index.js"]

# Runtime in final image; measure the resulting image rather than assume a size
FROM node:20 AS builder
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:20-slim
WORKDIR /app
COPY --from=builder /app/dist ./dist
COPY --from=builder /app/node_modules ./node_modules
CMD ["node", "dist/index.js"]
```

Key techniques: multi-stage builds, slim/alpine base images, `.dockerignore`, layer ordering.
