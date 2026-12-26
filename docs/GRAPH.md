# Curating the graph

The version 1 graph projects a subset of [Factory ontology](https://github.com/bilGameForge/game-factory/blob/main/spec/ontology/kinds.json) into a cross-project catalog. [Machine vocabulary](../src/ontology.json) defines kinds and permitted edge endpoints. Each edge is an ordered source, predicate and destination. Genres are nodes. Use tags for style, role, species or tone. Preserve alternate designs as distinct records. Use sameAs only after identity review. A link never transfers rights.

A minimal curation.json or import pack looks like this.

```json
{
  "version": 1,
  "nodes": [
    {"id":"character.harbor.iris","name":"Iris","attributes":{"role":"ferryman"}},
    {"id":"story.harbor.fog","name":"The last crossing","status":"proposal","summary":"Iris waits for a passenger who left yesterday."}
  ],
  "edges": [["story.harbor.fog","features","character.harbor.iris"]]
}
```

Use lowercase kind.namespace.slug IDs. Import files remain live inputs and are reread at refresh. Identical records coalesce. Conflicting definitions, unresolved links and incorrect endpoint types fail validation. Add notes instead of overwriting an imported definition. A note can reference another note. Record author, source URL, revision, license and canon status when known. Missing rights require review. Public references in the starter are pointers to upstream metadata. The story is a new proposal.

## Discovery and limits

Root scans check up to three directory levels, stop at recognized projects and skip hidden folders, common tooling, build outputs, symlinks and folders with .universe-ignore. Index HTML, Factory plans, Godot files, Rust, Go and JavaScript manifests with source trees are discovery hints. Use explicit --game or --library for unusual layouts and use alias=PATH to separate colliding names. For collisions in automatic scans replace the affected root in config.json with explicit sources. The source map resolves logical keys to local roots.

Adapters read design/project.json, game/data/ontology/*.ontology.json, character/v1 profiles, fighter rosters, sprite metadata and Factory INDEX.json or assets/index.json. Unindexed libraries and game assets folders fall back to media filenames. Documents are references. The scanner does not infer canon from prose. Review candidates and add missing cast, genres and story beats manually. JSON inputs are limited to 16 MiB per file. Use trusted local trees and inspect imports before opening them.

config.json lists sources. curation.json is yours to edit. graph.json, sources.json and index.html are regenerated. Back up the config, curation and imported packs. The graph can contain sensitive metadata even without absolute paths. Publish only a separately reviewed subset.
