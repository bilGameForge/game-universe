# Browse the private model vault

From the Game Universe checkout, index trusted source directories and launch the local reader.

```sh
./vault index ./input/models
./vault serve --port 8423
```

Replace the example input path with your model directory. Open [Model Vault](http://127.0.0.1:8423/) in a WebGL 2 browser. Press Ctrl+C in the serving terminal to stop. Use the same `--home DIR` for each command if you choose another vault. The browser makes no provider calls.

Search names, prompts, tags, character and game associations, task IDs, hashes and paths. Combine terms to narrow results. Filter by provider, format or location count. Refresh reloads the catalog after CLI changes. Use `./vault verify` for a full integrity check. The **Multiple paths** filter identifies records with several indexed copies, including intentional archive copies. Locations reflect the last index with its file size and modification checks. Verify rights and backups before reusing or removing files.

## Offline model previews

Clone [Game Factory](https://github.com/bilGameForge/game-factory) beside this repository or set `BGF_FACTORY` to its trusted checkout. The server exposes only the required Three.js modules from the fighter template. No CDN is needed. Drag to orbit, scroll to zoom, choose **Spin** for automatic rotation, or select an embedded animation and press **Play**. Reset view restores the framing.

Use self-contained GLB 2.0 files up to 128 MiB. Other formats and files requiring external textures or unsupported codecs remain searchable. For Meshopt-compressed GLBs, install the optional pinned decoder once in your private vault with Node and npm.

```sh
npm install --prefix "${BGF_VAULT_HOME:-$HOME/.local/state/game-universe/vault}/runtime" \
  --ignore-scripts --no-audit --no-fund --save-exact meshoptimizer@0.24.0
```

For an explicit `--home DIR`, use `DIR/runtime` as the prefix. Reload the page after installing. Only preview trusted assets. Compressed content can require much more graphics memory than its file size.

## Privacy

The reader binds to 127.0.0.1 and rejects foreign host and browser origin headers. It has no login. Anyone with access to this local listener can read prompts, file paths and model data. Keep it on a trusted machine and do not forward it. The model endpoint accepts a lowercase SHA-256 digest present in the catalog. It checks the GLB header, length and hash before sending the bytes. Refresh the index if files move or change. The browser displays source cost, dates and rights only when supplied.

## Coverage and recovery

The archive card counts unique files with a managed copy. Filter missing files separately from available files awaiting archival. Provider cards show locally tagged files, recorded jobs, outstanding listed artifacts and the last general sync attempt per provider. Task history can include expired jobs. These counts cannot establish Studio totals. Use Recovery command or expand a task and run its suggested command in your terminal. Refresh after syncing. The browser stays read-only.
