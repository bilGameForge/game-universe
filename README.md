# ✦ Game Universe

A cross-game reading room for characters, stories, attributes and asset references. Start with the [Game Factory Handbook](https://github.com/bilGameForge/game-factory-handbook). This repository holds the reusable catalog builder, browser and a [public starter collection](examples/reading-room.json). Your own library stays local.

Follow Ned the Pharmacist from the tournament roster to his reference art, read a proposed story with Perring Parkway Pete, and leave a continuity question. Search by name, tag or linked genre. Select a connection to follow it in either direction.

## Model Vault

[Catalog existing 3D models](docs/VAULT.md), archive available Meshy and Tripo results, preview GLB animations and connect assets to games and characters. Start with `./vault index PATH` and `./vault serve`.

## Getting started

Python 3.10+ on Linux or macOS, no packages to install. Clone this repository, enter it and choose **one** starting point.

```sh
./universe init                                      # blank collection
./universe init --import examples/reading-room.json    # public starter
./universe init --root ~/games --root ~/other-games   # scan existing work
```

Then run `./universe serve` and open [the reading room](http://127.0.0.1:8422/). Ctrl+C stops the reader. Alternatively open the generated index.html offline. With sibling Factory and Handbook checkouts, use `bgf universe` in place of `./universe`.

```sh
./universe add --game harbor=./my-game --library ./art
./universe add --import ./input/characters.json
./universe refresh
./universe check
```

Use absolute paths or paths relative to the current directory. The default collection lives in `~/.local/state/game-universe`. Supply `--home DIR` on each command to switch collections. Keep it separate from all sources. Refresh after source changes, then reload the browser. No project scripts run and no binaries are copied.

## Write and share

Use **Story desk** on any record to download a linked note. Move it to a stable private folder and add it with `./universe add --import PATH`. A recipient needs the referenced ID. For a complete portable pack include the related nodes and edges. Review rights and redact private fields first. Edit curation.json in your collection to author characters, stories, genres and relationships. See the [graph guide](docs/GRAPH.md).

The browser shows local paths and unpublished metadata. Only serve on a trusted machine. The loopback page is readable by local users. Never publish the generated HTML, source map or config. The starter references public repositories. Assets and character rights stay with their owners.

| Directory | Purpose |
| --- | --- |
| src | Index adapters, ontology and standalone browser |
| examples | Portable public graph |
| input, output | Ignored local data apart from their guides |
| tests, scripts | Run `scripts/verify.sh` for offline checks |
