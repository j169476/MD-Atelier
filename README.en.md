# MD Atelier

[简体中文](README.md) · **English**

Let **Codex control Marvelous Designer (MD)**. Describe the garment change you want in plain language. Codex can inspect the pattern pieces in your open MD project, take measurements, edit outlines and sewing, and show you what changed.

MD Atelier connects Codex to MD through a local MCP server. You can review a plan and preview before applying an edit.

## Try asking Codex

> Measure the front and back side seams in my current project. Tell me the difference in millimeters on each side. Leave the project unchanged.

> Lower the center of the front neckline by 8 mm. Keep the shoulder seams and back piece unchanged. Show me the original and proposed outlines first.

> In a blank project, draft a 200 × 250 mm pocket piece and add an internal line 20 mm below the top edge.

> Check the sewing directions, simulate 40 frames, and show me the front view. Save a copy of the project and export a garment-only GLB without the avatar.

> Add collider.obj from the inbox as a collision avatar. It uses centimeters and Z up. Map the axes to X, Z, and negative Y. Keep my garment and current avatar.

> Simulate ten steps. Give me the median and maximum motion for each piece. Flag mesh edges that grew by more than 20%.

> Pack the garment UVs into 0–1 on a working copy. Bake all six maps at 2K, check the UVs and material links, and put the OBJ, MTL and textures in a ZIP.

> Bind walk.mdd from the inbox to my OBJ collider. Set playback to frames 0–90. Let the garment settle for ten frames and record frames 10–90. Include materials and UVs, and give me a Blender scene I can play after unzipping it.

## Animation in v0.5

- **Animate an OBJ collider.** The `bind` action in `md_animation` accepts MDD or PC2. It checks the reference vertices, saves a checkpoint, appends an animated copy and verifies positions at the first, middle and last frames before removing the static collider. The replacement gets a new identity. Avatar rigs and materials are excluded.
- **Control playback and recording.** `range` sets the native MD playback range and a simulation range scoped to the plug-in session. `seek` jumps to a frame and reads it back. Start a take with `record`, query `progress` or `cancel` at a frame boundary. Pre-roll settles the cloth before the first exported frame.
- **Deliver a moving garment.** `md_export` with `format=animation` bundles an indexed OBJ, MDD, MTL, textures and timing metadata. Use `makeBlend=true` to add a ready-to-play `garment.blend` with one object per exported piece. Extract the whole ZIP and keep its caches and textures next to the scene.

**Dependencies.** The tested MD Python build has no direct MDD binding API. Cache conversion and `.blend` creation use a local Blender background process, tested with Blender 5.3.1. The plug-in searches the standard Windows installation directory. For a custom installation, set `MD_ATELIER_BLENDER` to the full path to `blender.exe` before launching MD. Seeking, recording an existing animation and exporting the base OBJ + MDD bundle can run without Blender.

[Animation guide](docs/USAGE-v0.5.md) · [Live test notes](docs/ACCEPTANCE-v0.5.md) (Chinese) · [Frame verification data](docs/acceptance-v05.json)

## OBJ and simulation in v0.4

- **Append a collider.** `avatar.import` reads OBJ positions and faces as a collision avatar. Set the unit or scale, signed axis mapping and translation in millimeters. The collider excludes materials and rigging.
- **Export textures.** `md_export` can retain the current UVs or use `unifiedUV` with a choice of diffuse, normal, roughness, metalness, opacity and displacement maps. For a single tile, apply a separate `uv.layout` plan first. It saves a checkpoint and changes the active UVs. Inspect `artifact.obj` for the actual files and checks.
- **Check motion.** `simulate` counts successful `Simulate(1)` calls by default and compares topology, displacement percentiles and per-piece edge lengths. This MD build exposes no independent solver counter. Stationary meshes, topology changes and uncertain batch step counts return `partial` with an explanation.

[Examples and parameters](docs/USAGE-v0.4.md) · [Live test notes](docs/ACCEPTANCE-v0.4.md) (Chinese) · [Machine-readable results](docs/acceptance-v04.json)

## Quick start

You'll need Windows, a version of Marvelous Designer that supports Python plug-ins, Node.js 22 or later, and the Codex CLI on your PATH. The integration was tested with MD Enterprise 2025.1.107 and Node.js 24 on Windows.

### 1. Install and register the MCP server

```powershell
git clone https://github.com/j169476/MD-Atelier.git
cd MD-Atelier
npm ci --ignore-scripts
npm run setup
npm run register
```

`setup` generates `runtime/MD_Atelier.py`. The registration command adds `md_atelier` to Codex. The plug-in runs with MD's embedded Python and needs no extra Python packages.

### 2. Start the plug-in in MD

1. Sign in to MD and open the main workspace.
2. Go to **Script → Plug-in Manager → +**, select the generated `runtime/MD_Atelier.py`, and confirm.
3. Select **Script → Plug-in → MD_Atelier**. Repeat this step each time you restart MD.

If the plug-in menu is empty, open Plug-in Manager, confirm the existing MD_Atelier entry, and check the menu again. If you move the repository, regenerate the loader and update the registered paths.

### 3. Check the connection in Codex

Start a new Codex conversation and ask “Connect to MD and tell me how many pattern pieces, sewing groups, and avatars are in the current project.” You can also check the connection from the repository directory.

```powershell
npm run doctor -- --codex
```

A successful check lists 18 tools and reports the MD version and current project state.

To upgrade an existing installation, update the source and dependencies in its original directory, rerun `npm run setup` and restart the plug-in in MD. Check that Codex points to the same installation and confirm `md_capabilities.pluginVersion` is `0.5.0` in a new conversation.

## Working copies and editing limits

- **Review changes first.** Codex can inspect a project, measure pieces, flag problems, and generate a plan with a 2D preview. Before applying fine edits, the plug-in saves a checkpoint. It then reads the geometry back from MD to verify the result.
- **Keep the original.** Back up important projects. Place trusted ZPRJ files in `inbox/` and open them through the plug-in to work on separate copies. Saved copies, checkpoints, and exports go under `runtime/`.
- **Check the drape.** Some edits rebuild pieces and can change native IDs, UVs, or 3D draping. The editor supports standard internal lines and single-pair, full-edge sewing. Custom fold settings are read-only. Simulate again when needed.
- **Check files before sharing.** Native MD files can contain account names or local paths. This repository excludes garment projects, avatars, asset libraries, and runtime records.

## Examples and documentation

- Run `npm run demo` to create the [Atlantic sleeveless dress](examples/atlantic.json) in MD. This modifies the active project and requires a fresh, empty scene and the local `FV2.1_Mannequin.avt` avatar.
- [Project and measurement guide](docs/USAGE-v0.2.md) · [Fine editing](docs/USAGE-v0.3.md) · [Tool reference](docs/TOOLS.md) · [Codex workflow](skills/md-workbench/SKILL.md) (Chinese)
- [v0.3 live tests](docs/ACCEPTANCE-v0.3.md) · [Machine-readable results](docs/acceptance-v03.json) · [v0.2 live tests](docs/ACCEPTANCE-v0.2.md)
- `npm test` and `npm run preview:edit` run offline and require a separate Python 3.11+ installation. `npm run test:live` and `npm run test:edit` operate on a running MD instance and require a blank scene and a local `inbox/Atlantic.zprj`.
- `npm run test:obj` creates its own OBJ and sewn panels in a fresh, empty MD project. It checks avatar import, motion and texture files, then compares the final blank scene to its starting checkpoint.
- `npm run test:animation` generates a collider, MDD and PC2 in an empty MD project. It checks binding, seeking, pre-roll, cancellation, continuous recording and Blender playback. Requires Blender.

## License

[MIT](LICENSE) © 2026 Ning_Yi
