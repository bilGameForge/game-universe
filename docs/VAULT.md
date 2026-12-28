# Model Vault

Use the local catalog before commissioning another 3D generation. The vault can retrieve existing artifacts. It cannot submit, convert or regenerate a model. It never deletes project files or charges an account for a new task.

Run from game-universe on Linux or macOS with Python 3.10+. The equivalent Factory command is `bgf vault` when Factory, Handbook and Universe are sibling checkouts.

## First run

```sh
./vault index /path/to/game-projects /path/to/3d-exports
./vault inventory
./vault search "rigged knight"
./vault lookup --path /path/to/download.glb
./vault lookup --provider meshy --id TASK_ID
./vault serve
```

Open [Model Vault](http://127.0.0.1:8423/). Check the stored paths, original task, prompt, available licensing evidence, geometry and animations before deciding on reuse. Follow the [viewer guide](VIEWER.md) for offline previews and the Meshopt decoder. Search expands a small [controlled vocabulary](../src/model-terms.json) locally. It has no hosted embedding dependency. A match by name or meaning is a suggestion. Only file digests prove byte identity.

Each command takes `--home DIR` after its name. The default is ~/.local/state/game-universe/vault. BGF_VAULT_HOME overrides it. Choose a private directory outside the source trees. No provider key is needed for local commands. Keep this directory and every generated snapshot out of Git. The viewer is readable by users of this computer.

## Index and archive

- Run `./vault index` to refresh remembered roots. Repeated imports preserve tags, multiple source paths and matching provider references. Use `inventory --details` for JSON records. An unchanged size and modification time allow cached hashes.
- `./vault archive` explicitly copies one verified version of each available digest into private objects/. Index alone uses the originals in place. Keep project resources alongside multi-file formats. See [local formats and limitations](LOCAL-MODELS.md).
- `./vault verify` checks every known location against SHA-256, returning a failure on missing or corrupt paths. Historical unavailable records remain visible. Re-index changed sources, review warnings and back up catalog.sqlite3 and objects/ together while no writer is active.
- Use `./vault scan --all --key-files` to update provider history, then `./vault jobs` to review it. `./vault sync --all --key-files` downloads missing, accessible results using current links. Use a single provider when only one key is available. See [provider scope, retention, limits and key setup](PROVIDERS.md). Missing, failed or expired jobs do not justify new paid work.

## Connect to Game Universe

```sh
world="$HOME/.local/state/game-universe"
./vault tag SHA_PREFIX style:medieval rigged
./vault graph --connect "$world"
./universe add --import "$world/vault/vault.json"
./universe check
```

Use an existing Universe or initialize one first. The prefix must uniquely identify a file with at least eight hexadecimal digits. Add `character:character.harbor.iris` or `game:game.harbor` with actual Universe IDs to create depicts and uses links. Remove tags with `tag SHA_PREFIX TAG --remove`. The connected export also links files inside known game folders. It excludes local paths, remote prompts and keys. Names and tags can still be private. The generated graph uses stable asset.vault.SHA256 IDs and a library.vault node. Its records point to the viewer on port 8423. Repeat graph and universe refresh after changes.

## Scheduled retrieval

The [archive script](../scripts/archive-vault.sh) refreshes remembered roots (including configured Studio inboxes), archives new files locally and checks the last seven days of Tripo history and the visible Meshy history. It attempts up to 100 new files per provider per invocation. Each transfer is capped at 1 GiB and checks for at least 2 GiB free before starting. Review the initial inventory and disk capacity before enabling unattended downloads. Monitor the journal for unavailable, deferred and failed results. The timer is opt-in.

For Linux user services, adjust ExecStart in the sample service for your checkout and replace --all with meshy or tripo for a single account. Test once from a terminal using the private key files, then install the user timer.

```sh
scripts/archive-vault.sh --all
mkdir -p ~/.config/systemd/user
cp examples/systemd/bgf-vault.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now bgf-vault.timer
systemctl --user list-timers bgf-vault.timer
journalctl --user -u bgf-vault.service -n 20
```


Run `bgf vault studio` once to register both [Studio export inboxes](PROVIDERS.md#studio-export-inboxes). The timer runs at 06:00 and 18:00 local time with up to five minutes of jitter while the user service manager runs. Check `systemctl --user list-timers bgf-vault.timer` and `journalctl --user -u bgf-vault.service`. Disable with `systemctl --user disable --now bgf-vault.timer`. A managed copy counts as another location. The archive protects against losing originals on disk, but disk failure still requires a separate backup.

## Before submitting paid work

Factory and Pipeline can call the read-only preflight check on a configured vault. To inspect a proposed request manually, pipe one JSON object to the command.

```sh
printf '%s' '{"provider":"meshy","name":"knight.png"}' | bgf vault preflight
```

Use provider meshy or tripo with one or more of name, prompt, image_sha256 (original reference bytes), or task_id. Exit 3 reports candidates by digest prefix, 0 means no candidates, and other failures require investigation. Inspect a prefix with `bgf vault search PREFIX`. Matches include archived or missing records, synonymous names, task IDs scoped to a provider and known image digests. Metadata can be incomplete. This is no guarantee of uniqueness, ownership or compatible rigging. Keep generated sidecars with the models and index outputs before another run.

When an intentional variant is authorized, set `BGF_VAULT_REVIEWED=1` only for that submission after review. Never persist it. Existing spending limits and consent requirements still apply.
