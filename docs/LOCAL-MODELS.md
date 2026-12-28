# Catalog models already on disk

Start with the existing project and library folders. Pass specific downloads instead of indexing an entire personal downloads directory. No provider keys are needed.

```sh
./vault index ./games ./shared-assets ./downloads/knight.glb
./vault inventory
./vault search knight
./vault index
./vault verify
```

The first command remembers the roots. Running `index` without paths revisits them. SHA-256 identifies the bytes across different filenames and locations. The scan reuses a digest when file size and nanosecond modification time match. It rereads metadata even for unchanged binaries. Use `verify` to rehash the files independently, especially after a restore that preserved timestamps.

Indexing leaves originals in place. Use `./vault archive` when you need a managed copy and have space for it. Keep the vault outside the source folders. A standalone OBJ or glTF can depend on external materials, buffers and textures. Preserve those project folders separately. ZIPs are indexed as whole files and never extracted.

## What is recognized

- GLB, glTF, FBX, OBJ, STL, 3MF, USD, USDZ, USDA, USDC, PLY, Blender, DAE, Alembic, VRM and ZIP files with Meshy or Tripo prefixes.
- Meshy MCP metadata binds each stage to its own task through the listed filenames. History supplements the root task only. Filenames alone cannot prove a particular generation.
- Meshy and Tripo JSON sidecars and game-pipeline provenance associate task IDs, available credits and costs with local outputs. Estimates stay separate from reported charges.
- Tripo Studio task.json can identify a model when it names that file or there is only one candidate. The model ID, creation task and conversion filename ID are distinct. A conversion cannot by itself prove that the original has been archived.
- Factory asset.json provides library tags and licensing evidence. A manifest.json entry whose original hash differs from its stored model is marked as a normalized derivative.
- The scan skips links, empty models, hidden subdirectories, common dependency and generated graph directories, fixtures and folders marked with .universe-ignore. Sidecars over 4 MiB or invalid JSON produce warnings. A descriptor with a mismatched size or hash cannot authorize reuse.

Use trusted local folders. Filenames, prompts and tags can contain private information. Keep the catalog private. A hash match identifies identical bytes, not the rights to use them. Check the original license before reuse. Unknown task IDs or alternate encodings may still need a transfer to establish identity.
