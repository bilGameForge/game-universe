# Download existing Meshy and Tripo assets

Run from the game-universe checkout, or replace `./vault` with `bgf vault` in a configured Factory workspace. Start by cataloging local models and sidecars. Keep the same vault home across commands.

```sh
./vault index /path/to/games /path/to/model-exports
./vault inventory
./vault scan --provider meshy
./vault scan --provider tripo --days 31
./vault jobs
./vault sync --provider meshy --limit 10
./vault sync --provider tripo --id YOUR_TASK_ID
./vault sync --all
./vault verify
```

Supply `MESHY_API_KEY` or `TRIPO_API_KEY` through a private environment. Never paste keys into issues, shell history, the collection or a plan. The optional `--key-files` flag also permits reading the matching variable from an owner-only `~/.meshy-api-key.env` or `~/.tripo3d.env` file. Use `--all` only when both providers are configured.

Scan reads task metadata over HTTPS and updates the local jobs table. Sync also downloads files. Both use GET only and never submit generation, conversion or deletion requests. A sync re-queries providers for current links. Repeating `--id` selects individual tasks **instead of** history enumeration. Use a single provider for targeted requests. The transfer limit counts files per provider, including previews and textures. It does not limit metadata calls.

## What the API keys can see

* [Meshy Tasks v2](https://docs.meshy.ai/en/api/v2/tasks) supports a unified task list, including [legacy v1 tasks](https://docs.meshy.ai/en/api/migrate-to-v2/reference). The scanner uses pages of 100 and follows has_more. If page 255 still has more, it returns an error rather than claiming a complete archive. Use known older IDs individually. The [retention policy](https://docs.meshy.ai/en/api/v2/asset-retention) explains the short download window. Check each expires_at, commonly just three days after completion.
* [Tripo Usage History](https://developers.tripo3d.ai/en/docs/account-usage-history) lists successful jobs for **one API key**. Scan separately for each key. The default is the last 31 days. For longer periods pass `--days N` (1–3650). The adapter splits ranges into windows of at most 31 days, follows cursors, and gets [task details](https://developers.tripo3d.ai/en/docs/task-query) by ID. Recent work may still be running or absent, so repeat scans with overlap. Explicit IDs also work for jobs outside history. Tripo's default file retention is seven days. Charges on unfinished tasks may be reservations.
* Neither adapter grants access to assets available only in a separate web or Studio library. Import those exports locally. A missing task may be outside the key's scope or deleted. Expired links cannot recover files. Prior local copies remain useful.

## Archiving policy

Run sync at least daily for active accounts, using a trusted scheduler or the suite's automation. Monitor exit status and review failed, unavailable and deferred counts. Keeping API history alone does not preserve the files. Secure the catalog and maintain an independent backup.

The vault identifies each remote artifact by provider, task ID, role and format. The first primary GLB uses role `model`, other primary formats use `model-EXT`, and variant, material, animation and reference roles retain descriptive field names. Keep original provenance sidecars so local indexing can identify prior downloads. Without a trusted ID or expected digest, the first transfer may be necessary to establish content identity. Do not assume two models with the same title, filename or prompt have identical contents.

The adapter extracts supported output URLs and provider-hosted references when available. HTTPS downloads accept assets.meshy.ai and Tripo subdomains of tripo3d.ai or tripo3d.com on the default TLS port. Other hosts, user-supplied external references, inline data and unknown formats are excluded. The downloader rejects redirects, HTML, empty or truncated responses and files above 1 GiB. Each API page is capped at 16 MiB. The provider key is attached only to requests to the fixed API host. Signed URLs are transient, never use them as catalog identifiers. The local catalog may contain prompts and cost or authorship information, so keep it private. Review usage rights separately.

## Offline tests

Run `python3 -m unittest discover -s tests -p test_providers.py`. The fixtures exercise paging, expired and missing tasks, service failures and credential separation without API access.

## Studio export inboxes

Run `bgf vault studio` to create and scan private meshy and tripo folders under the vault's studio directory. Save completed exports there, ideally one ZIP per multi-file model including textures, reference images and project metadata. For individual models put matching JSON sidecars alongside them. Run the command again or wait for scheduled indexing. ZIPs are kept intact, including those without provider prefixes. Folder tags indicate export provenance only. Only explicit metadata can associate a task ID. Keep originals until verification.

The [Meshy usage endpoint](https://docs.meshy.ai/en/api/v2/usage) can list web and agent usage on eligible team plans. This is billing history, with no guarantee of download access. The regular sync uses account task endpoints. The inbox provides a local route for Studio-only files from either provider. It cannot enumerate a private browser library or establish completeness.
