# AGENTS.md — comfyui-stylebook

Visual styles for ComfyUI, every one with a rendered preview you can browse before you commit. Each ships a written description, a keyword list, a matching negative prompt, plus artists with descriptors. Zero dependencies, fully offline. Built on ComfyUI V3 API, category: `conditioning/stylebook`.

**Deep references:**
- `ARCHITECTURE.md` (chain protocol, layout, design rationale — read before engine changes)
- `docs/custom-styles.md` (field reference for `user_styles.json`)
- Before publishing or investigating Manager visibility, read [Registry release checks](docs/registry-release-checks.md).

## Current state

_Last verified: 2026-12-23_

- **Status:** `main` is v0.23.2: the readout is the node's `ui` output, so it returns after a reload once the workflow runs and only reaches the window that queued the run; auto-advance shows in the `cycle_index` label and wraps at the current pool size; CRT Phosphor was reworded. 0.23.1: mode switches and saved Pick workflows show the right widgets on frontend 1.62.3 and in Nodes 2.0, the node-face readout stays after a job, every node has a help page (`js/docs/`), a few tiles were reworded, and the modifiers were checked on Krea 2 as well as Chroma (`ARCHITECTURE.md`, "A tile proves one model"). 0.23.0 was a review of every older tile. Styles whose tile cropped the head or needed its own subject have one (`STYLE_SUBJECT` and `_PORTRAIT_STYLES` in `scripts/build_previews.py`), wording that drew the wrong thing in real prompts was rewritten, search ignores accents in the picker and on the public pages, and the example workflows (`example_workflows/`, listed in ComfyUI's template browser) and `user_styles.example.json` now ship to the registry because the README tells the reader to use them. Nothing merges to `main` until the maintainer says so. Published to ComfyUI Manager but unadvertised. `.github/workflows/publish_action.yml` fires on a `pyproject.toml` version change on `main` - a commit touching nothing the registry ships needs no bump. `.comfyignore` says what the registry package leaves out; its patterns are gitignore-style, so root-only ones carry a leading slash.
- **Works:** all five nodes (Style, Artist, Modifier, Blend, Sheet) over the `STYLEBOOK_CHAIN` protocol; a rendered preview tile for every style and every modifier on all six axes, packed into WebP sprite atlases; the two-line node-face readout (our own widget, fed by the node's `ui` output so a cached node and a reopened tab show it too) plus Copy-resolved-prompt and Pin-this-pick context items; the right-click Auto-advance cycle toggle (advances once per queued item, so Batch count walks consecutive entries — see `ARCHITECTURE.md`); the "New in x.y.z" tab, new ribbon and A-Z/Newest sort driven by `data/versions.py`; optional `user_styles.json` validated and merged at load; the public gallery plus artist and modifier reference pages on GitHub Pages; the full CI gate including a jsdom frontend suite and a no-GPU preview `--check`. `python tests/validate_data.py` reports the true totals.
- **In progress:** nothing; content rounds are next. 0.23.0 tile lessons: a technique's metaphor gets drawn ("spotlight" a stage lamp, "haze" and "mist" fog, "serpentine" tentacles, "tunnel effect" a tunnel, "needle" a needle, "camera mounted" a camera, "laid like a mosaic" tiles, "thread-like" stray hairs), so describe the result on the surface; a hue left unnamed ("one hue in the shadows") is drawn as a split or a colour block, and a list of vivid colours paints the face in them, so say "natural colour" and name a period or a print process instead (this fixed Technicolor, C-print and coloured pencil); process steps give a tutorial collage. 0.22.0 tile lessons: a regional painting tradition shown with the category's seated figure drifts to its best-known neighbour (Mongol zurag came back Mughal, Rinpa a blob), and a `STYLE_SUBJECT` its own painters used fixes it; "ghosts" draws people; "figures", "animals" and "cloud motifs" scatter those objects over the picture; name the thing exactly ("felt tents" drew tipis, "round white yurts" did not); a dark tone listed beside a light one blacks out faces. 0.21.0 tile lessons: a colour named as a noun ("green-blue cast", "cool blue-white balance", "red, green and blue filters") floods the tile or draws colour blocks, so describe what the colour does; the photography category's waist-up subject renders headless figures for portrait processes, fixed by a head-and-shoulders `STYLE_SUBJECT`; "calendar" in a style's text draws a calendar grid; a fisheye with "circular vignette" and a small room renders a tunnel. Registry (checked 2026-12-23): every release is Flagged on known false positives until a reviewer clears it; Comfy-Org/registry-backend#296 is the open review request; its last comment names the version to review (`docs/registry-release-checks.md`). 0.20.1 stopped shipping `ARCHITECTURE.md` (the README links it by URL) and `docs/registry-release-checks.md`, which held half the findings; 0.21.1 removed the recreate code's `.connect()` calls; `.bind()` and `os.environ.get` are real API uses and stay. 0.19.0 found that the tile subject pulls every craft style toward a mounted piece on a backing, and "background included in the cut layers" dropped the mat; 0.18.0 found that material styles need the "statue of the subject" framing. Older history is in `git log`.
- **Known gaps / next steps:** after a browser reload the readout is blank until the next run. Settled non-gaps, worth not re-deriving: the `era` and `mood` axes are closed to new records and `color_grade` was audited with nothing to add (`ARCHITECTURE.md` says why); artist preview tiles are declined; there is no CONDITIONING-output node. Operational facts: `build_previews.py --build` exits non-zero when it cannot reach ComfyUI - trust it only when run in the foreground, since a backgrounded wrapper reports its own status; it refuses to render without an explicit `--model`, and skips modifier tiles without `--modifiers`; ComfyUI caches the Python data layer at startup, so new entries fail node validation until it restarts; the namesake detector cannot see an adjectival label ("Sirkian Melodrama"), so those are declared by hand; a bulk insert script must refuse an id that already exists (one overwrote Sosaku-hanga in 0.22.0, caught in the diff), and a duplicate check must fold accents; `--prune` clears removed styles but not a removed modifier's manifest entry, which is deleted by hand.
- **Deep docs:** `ARCHITECTURE.md` (design rationale, writing rules, caching and cycle mechanics), `docs/custom-styles.md` (`user_styles.json` fields).

## Architecture in 60 seconds

- **Chain protocol.** Every node takes an optional `style_chain` and emits one on a dedicated `STYLEBOOK_CHAIN` socket type (not STRING — prevents silent miswiring). Carries JSON: style + modifiers + artists + user_prompt metadata.
- **Five nodes.** Style (exclusive medium axis), Artist (additive, chainable), Modifier (one per axis), Blend (two styles at a ratio), Sheet (one subject, many styles as a list).
- **Gallery-first UX.** Each style ships a rendered preview image. Open gallery → look → click. Every artist has a written descriptor so the look lands even when the model doesn't know the name.
- **Three composition rules** (differ on purpose): style = exclusive replacement; modifiers = per-axis additive; artists = chainable additive.
- **Plain Python + plain JavaScript.** No OS-specific calls, paths via `pathlib`, nothing shells out. Runs the same on Windows/macOS/Linux. Test suite runs on a machine with no ComfyUI installed.
- **Generated JS data.** `js/stylebook_data.js` is generated — never edit by hand. `js/stylebook_gallery.js` is hand-written and the generator never touches it.

## Layout

| Directory / File | Purpose |
|------------------|---------|
| `data/styles/` | One module per category, each a dict of style records |
| `data/artists.py` | Artist records, keyed by id |
| `data/modifiers.py` | Modifier records grouped onto six axes (`era` and `period_dress` are a deliberate pair — see `ARCHITECTURE.md`) |
| `data/user_data.py` | Validates and merges optional `user_styles.json` |
| `stylebook_nodes/` | Engine (pure functions), schema options, node classes, routes |
| `js/` | Frontend: gallery, readout, cycle, shared helpers, generated data, previews |
| `js/stylebook_data.json` | Generated corpus, fetched on first picker open — a `.json` so ComfyUI's `**/*.js` glob does not parse it at app start |
| `data/versions.py` | Generated: which release each entry first shipped in |
| `js/docs/` | Help page per node, shown by ComfyUI; a test holds each to its node's sockets |
| `js/previews/` | Sprite atlases + index.json, served statically and shipped to the registry |
| `previews/` | Build ledger: `manifest.json` (tracked) and gitignored source renders |
| `scripts/` | Build and validation tooling (not shipped to registry) |
| `tests/` | unittest suite, data-layer validator, comfy_stub, jsdom frontend tests |
| `docs/` | custom-styles.md (user_styles.json field reference) |
| `docs/gallery/` | Generated public style gallery, served by GitHub Pages from `main` |
| `docs/reference/` | Generated public artist + modifier reference pages, same serving |

## Build / test / run

```bash
# Install (drop into ComfyUI/custom_nodes/)
# No pip install needed — zero dependencies

# Regenerate JS data after any change under data/
python scripts/generate_js_data.py

# After adding styles, artists or modifiers
python scripts/stamp_versions.py --stamp

# The full gate, in the order CI runs it (.github/workflows/ci.yml)
python tests/validate_data.py
python -m unittest discover -s tests -t .   # -t . is required
python scripts/stamp_versions.py --check
python scripts/generate_js_data.py --check
python scripts/dump_frontend_fixtures.py --check
python scripts/build_previews.py --check    # no GPU needed for --check
python scripts/build_gallery_page.py --check
python scripts/build_reference_pages.py --check
npm run test:frontend
python -m ruff check .
```

Rendering new preview tiles (`build_previews.py --build`) needs a running ComfyUI
and a Chroma checkpoint named explicitly via `--model`; `--check` needs neither.

## Conventions & gotchas

- Zero dependencies. Python ≥3.10. Drops into ComfyUI's `custom_nodes/` — no pip install.
- The chain socket type (`STYLEBOOK_CHAIN`) is distinct from STRING by design — prevents silent miswiring when connecting prompt to style_chain.
- `js/stylebook_data.js` and `docs/gallery/index.html` are generated. Never edit by hand.
- `js/stylebook_gallery.js` is hand-written. The generator never touches it.
- One ordering rule, `data/ordering.py`, mirrored in the gallery by `Intl.Collator`
  and bound to it by a cross-check test. Modifier axes are exempt on purpose.
  Rationale in `ARCHITECTURE.md`.
- Sprite atlases: `previews/src/` is gitignored (rebuildable); `previews/manifest.json` drives incremental rebuilds. The packed atlases the gallery reads are `js/previews/`, which the registry package keeps.
- **Preview renders are deterministic.** `build_previews.RENDER["seed"]` is a
  fixed 42 for every tile, so a tile is a pure function of the text that
  produced it. An old-vs-new tile comparison is therefore *signal, not
  variance*: if a tile changed, the wording changed it. Reverting a record to
  its shipped text and re-rendering reproduces the shipped tile — confirmed on
  `fluorescent_overhead`, whose reverted tile differs from the committed one by
  ~1.0/channel, the same magnitude as untouched neighbours (WebP re-encode
  noise) against ~27 for a genuinely changed tile. Compare tiles by cropping
  them out of the committed atlas with `js/previews/index.json`; `previews/src/`
  is gitignored and holds only the newest render.
- **A franchise name goes in the label and aliases, not the prose or tags** —
  in the prose it summons the franchise's characters. Exceptions and the
  measured cases are in `ARCHITECTURE.md` ("Franchise names live in the label").
- A style whose label names a real person declares `namesake` on its own record,
  and that artist must exist. Finding a style named for someone and then nothing
  in the artist picker is the pack contradicting itself. A style label sharing a
  five-plus-letter word with a shipped artist label must either declare `namesake`
  or be exempted with a reason in `tests/validate_data._NAMESAKE_EXEMPT`.
- Every entry carries a release stamp in `data/versions.py`, which drives the
  gallery's "New" tab and newest-first sort. `stamp_versions.py --stamp` after
  adding content; CI fails on an unstamped entry.
- `js/stylebook_data.js` must stay small. ComfyUI imports every `.js` under a
  pack's web directory at app start, so the corpus lives in `stylebook_data.json`
  and is fetched when a picker first opens. A test enforces the size.
- **A style describes the rendering, not the subject.** Naming a place puts
  that place in the picture whatever the user asked for. A style that is
  genuinely defined by its setting (Liminal Space, Vanitas, Ikebana)
  declares an optional `scene` phrase instead; the validator rejects scene
  nouns in any style that has not, and the gallery badges the ones that
  have. Full rule and rationale in `ARCHITECTURE.md`.
- **Nor may it add an object.** Same rule, different noun list: a garment,
  a chair or a lamp in a style's positive text puts one in the frame. A
  style that genuinely brings an object with it (Fashion Photography,
  Magical Girl Transformation) declares the optional `depicts` phrase, and
  gets an `adds` badge. `object_artifact` and `craft_material` are exempt
  by category — both already mean "the subject is rendered *as* the thing".
  The rule is hot on modifiers with no escape at all. Rationale, and why a
  declared field beat an exemption map, in `ARCHITECTURE.md`.
- **A modifier's aliases are checked, and a modifier tile is measured, not
  argued about.** `_check_modifier_alias_content` rejects a scene or entity noun
  in a modifier's alias list: aliases never reach the encoder, but "submerged"
  and "neon street" were the only surviving evidence that two records still
  delivered a whole scene after their prose had been cleaned. And
  `MODIFIER_BASE_STYLE` in `scripts/build_previews.py` must anchor the scene and
  framing while asserting nothing about the rendering — too thin and the modifier
  renders *as the subject*, too assertive and it suppresses the axis. Both limits
  were found by A/B render, and `ARCHITECTURE.md` says to re-run that comparison
  rather than reason about it. A modifier names the light or finish's *behaviour*:
  naming its **shape** (edge, boundary, void, halo) renders an object, naming a
  **medium or place** renders a scene, and over-protecting the subject suppresses
  the axis. All three are invisible in text review and obvious in a tile.
- **A picker's layout follows the record, never the tab.** An entry shows
  everything it carries: a style has a picture and no descriptor, so tiles; an
  artist has a descriptor and no picture, so plain rows; a modifier has both,
  so rows with a 128px thumbnail. 0.14.0 shipped a per-*group* layout
  (`groupLayout` / `previewGroups`) because three modifier axes had tiles and
  three did not — missing data wearing a layout's clothes. Both are deleted:
  `activeLayout()` returns `config.layout` and `activePreviews()` returns
  `config.showPreviews`, ungated by the query, which is what stopped a search
  from dropping the pictures. The grid's className still belongs in
  `renderGrid()`, never the constructor. `PREVIEW_AXES` in
  `scripts/build_previews.py` is now `tuple(AXES)` and the frontend declares no
  axis list at all; `tests/test_previews.py` asserts that equality **and** that
  no `PREVIEWED_AXES` came back, so a seventh axis cannot ship picture-less.
- **The preview atlas index is keyed by picker *group*.** A modifier's group is
  its axis, which is why axis atlases needed no new lookup code anywhere. A
  modifier is addressed by *label* everywhere else in the pack, so the picker
  item carries `previewId` (the record id) for the atlas — ids are stable,
  labels get reworded. Modifier tiles live in `previews/src/mod/` and the
  manifest's `modifier_tiles` section because `chiaroscuro` is both a style id
  and a modifier id.
- `user_styles.json` is optional — `data/user_data.py` validates and merges it.
  A custom style's `scene`, `depicts` and `aliases` reach the gallery like a
  built-in's; `namesake` deliberately does not, because it promises a matching
  artist record that nothing can enforce for a user file.
- **A build step that produces artefacts re-verifies them before exiting 0.**
  `build_previews.py --build` re-runs `survey()` and `stale_atlas_revs()` after
  packing and fails with a named list, so "it exited 0" means "the artefacts are
  current" rather than "the code ran".
- Tests run without ComfyUI installed (comfy_stub provides a stand-in `comfy_api.latest.io`).

## Security

This file is **public-safe by default**. Never add local paths, credentials, API keys, personal data, infrastructure details, or subscription info.

Before pushing a change to this file or CLAUDE.md, run the maintainer's denylist
checker over both. It lives outside this repo (it is shared across repos, not
shipped here), so use the path from your own environment notes; it must exit 0.

Deep architecture, chain protocol, and design rationale: `ARCHITECTURE.md`. Custom style field reference: `docs/custom-styles.md`.

## Maintenance

**Update rule:** When you change the architecture, build/test commands, or conventions, update this AGENTS.md in the same commit. Keep under 200 lines. Link to `ARCHITECTURE.md` and `docs/custom-styles.md` for detail.

**CLAUDE.md:** One-line shim: `@AGENTS.md`.

**New-repo rule:** Create AGENTS.md in the first session a new repo is worked on.

**No-overlap rule:** Explanatory prose lives in one file. AGENTS.md = agent-facing summary; `ARCHITECTURE.md` = deep reference; `docs/custom-styles.md` = field reference. Identical build/test commands may be restated verbatim. Explanatory prose must not be duplicated — link instead.
