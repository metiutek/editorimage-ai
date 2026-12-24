<p align="center"><img src="frontend/public/logo.svg" alt="pedit logo" width="96"/></p>

<h1 align="center">pedit — open-source AI image editor you can drive with words (MCP)</h1>

<p align="center">
  <strong>A free, layered photo editor — a Photoshop / GIMP alternative — that an AI agent can use for you.</strong><br/>
  Layers, groups, masks, clipping masks, 27 blend modes, adjustment layers, clone stamp and healing brush, pixel art,
  plus generative fill, generative expand, image-to-image, text-to-image, background removal and upscaling —
  locally or with your own OpenAI, Gemini, Stability AI, Replicate or OpenRouter API key.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/MCP%20tools-83-blueviolet?style=flat-square" alt="83 MCP tools"/>
  <a href="https://glama.ai/mcp/servers/metiutek/editorimage-ai"><img src="https://glama.ai/mcp/servers/metiutek/editorimage-ai/badges/score.svg" alt="pedit MCP server on Glama"/></a>
  <img src="https://img.shields.io/badge/AI-local%20or%20your%20API%20key-brightgreen?style=flat-square" alt="Local AI or your own API key"/>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+"/>
  <img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT license"/>
</p>

<p align="center"><img src="docs/promo.gif" alt="pedit promo: an AI agent edits an image through MCP" width="720"/></p>

You say what you want in plain words — *"remove the background, extend the sky, make it warmer"* — and
it works on real layers while you watch. Grab the mouse and fix anything at any point. Works with
**Claude Code, Cursor, Codex, VS Code** and any [Model Context Protocol](https://modelcontextprotocol.io) client.

> 🇮🇹 Italiano: [README.it.md](README.it.md) · Sister project for video: [editorvideo-ai (vedit)](https://github.com/metiutek/editorvideo-ai)

## Install — 3 steps

**1. Install uv** (it installs Python apps for you), then close and reopen the terminal.

| Windows (PowerShell) | macOS | Linux |
|---|---|---|
| `winget install astral-sh.uv` | `brew install uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

**2. Install pedit**

```bash
uv tool install "pedit-mcp[ai]"
```

`[ai]` adds local background removal and object removal.

**3. Open the editor**

```bash
pedit ui
```

The editor opens at <http://127.0.0.1:8770>. **Optional — let Claude Code edit for you:**
`claude mcp add pedit -- pedit-mcp`. Something wrong? `pedit doctor` says what is missing.
Installed from the repo? `pedit update` gets the latest version.

---

## What it is

pedit is an image editor of the ordinary kind: a canvas, a stack of layers, masks, blend
modes, adjustment layers, filters, layer styles, a brush, text and shapes.

The difference is that **everything you can do with the mouse, an AI can also do on command** —
the buttons, the built-in assistant and any MCP agent call the exact same operations. Nothing is
AI-only, nothing is mouse-only. So instead of twenty minutes with the pen tool you type:

> *"Remove the background, put her on a soft blue gradient, warm it up a little, and add the
> title at the bottom with a subtle shadow."*

and the layers appear in the panel, one by one. Wrong shadow? Click the layer and drag the slider.

**Nothing is destructive.** A filter is an entry in the layer's effects, a look is an adjustment
layer, the AI cut-out is a *mask*, an object removal is a *patch on a new layer*. Your photo is
never rewritten, and every step undoes with Ctrl+Z.

## What makes it work

| | |
|---|---|
| **An agent can actually edit** | 83 MCP tools that are the *same* operations as the buttons: layers and groups, clipping masks, painted masks, transforms, 33 filters and styles, 27 blend modes, looks, clone stamp, pixel art, crop, resize, AI tools, web search, export. |
| **Pixel art, cell by cell** | A pixel layer is a grid of cells stored as text: `add_pixel_layer(rows=["..aa..", ".abba."], palette={…})` draws a sprite at once, `pixel_paint` colors cells, lines, rectangles, ellipses and flood fills, `pixel_read` gives the grid back as ASCII art so the agent checks what it drew, and `preview(layer=…, grid=true)` numbers the cells. `source=<layer>` pixelates a photo into a few colors; changing a palette entry recolors the whole sprite. In the editor the brush paints whole cells. |
| **The agent sees what it did** | `preview` returns the real rendered image (with an optional coordinate grid, or zoomed on a box). `analyze_image` measures exposure, clipping, colour cast and sharpness, so corrections are measured, not guessed. |
| **It checks its own work** | `review_image` flags text cut by the edge or unreadable on its background, layers off the canvas, blown highlights, upscaled images — each with the tool that fixes it. |
| **AI locally, or online with your key** | Background removal (rembg/ONNX), object removal and spot healing (OpenCV, or a numpy fallback), and — with [ComfyUI](https://github.com/comfyanonymous/ComfyUI) or an online service — text-to-image, image-to-image, generative fill, generative expand and model upscaling. Online services with your own API key: OpenAI (GPT Image), Google Gemini (Nano Banana), Stability AI, OpenRouter, Replicate (FLUX…), any OpenAI-compatible endpoint; image-to-text with Gemini, OpenAI, Claude or a local Ollama vision model. |
| **The web, too** | `search_images` finds openly licensed photos on Openverse and Wikimedia Commons (no key) — or anywhere with your Brave Search key — and shows the agent a numbered contact sheet; `add_image(url=…)` downloads the chosen one into a layer, remembering its URL, license and author. `web_search` looks things up (Wikipedia without a key, the whole web with Brave) and `read_webpage` reads any page and lists its images. The **Web** button does the same by hand. Only public http(s) addresses, size-capped. |
| **It remembers you, and asks** | `remember` keeps your preferences (usual sizes, brand colors and fonts, looks you like or hate) in `~/.pedit/MEMORIA.md`, and every new document starts with them. `ask_user` shows clickable questions in the editor for choices that are yours, and every export waits for your yes. Every conversation is kept in `~/.pedit/chat/`, even for a photo you never saved: reopen the document and the assistant knows where you left off, or pick any past chat from the history. Type `@` in the chat to mention a file. |
| **Versions and your own looks** | `snapshot` keeps a named version before trying another direction; `compare_versions` says which layers changed and how much of the image (or shows both side by side); `restore_snapshot` goes back, with undo. `create_look` turns the filters of a layer into a look of yours, usable in every document. |
| **Same document, same pixels** | The document is a JSON file and the render is a pure function of it: the preview, what the agent sees and the exported file come out of the same code. |

## Driving it from an agent (MCP)

The running editor **is** an MCP server at `http://127.0.0.1:8770/mcp/`. An agent connected
there works on the document open in your browser, live:

```bash
claude mcp add --transport http pedit-live http://127.0.0.1:8770/mcp/
```

Or the classic stdio server, for agents that start without a UI (`open_ui` opens the editor on
the agent's document later):

```bash
claude mcp add pedit -- uvx pedit-mcp
```

Same JSON for Cursor, Codex, VS Code: `{ "mcpServers": { "pedit": { "command": "pedit-mcp" } } }`.

Typical flow:

```
project_create / project_open(photo) → [search_images →] add_image / add_text / add_shape / add_fill
  → analyze_image → auto_enhance or add_adjustment → apply_look
  → remove_background / set_mask / mask_stroke / inpaint / edit_image / expand_canvas
  → add_pixel_layer → pixel_draw / pixel_paint → pixel_read        (pixel art)
  → preview (look!) → review_image → export_image
```

`batch` applies a list of edits in one atomic call with one undo step, and `batch(look=true)`
returns the preview in the same round trip. The editing rules (look before claiming done,
measure before correcting, base before style, stay non-destructive, never export unasked) ship
inside the server instructions, so every client gets them.

## Pixel art

A pixel layer is a grid of cells kept as text: one string per row, one character per cell, and a
palette that says which color each character is (`.` is an empty cell). The agent writes it as
ASCII art and reads it back with `pixel_read`, so it never has to guess cells from pixels.

```text
add_pixel_layer(width=16, height=16,
                rows=["....kkkk....",
                      "...kyyyyk...",
                      "..kyykkyyk..",
                      "..kyyyyyyk..",
                      "...kyrryk...",
                      "....kkkk...."],
                palette={"k": "#1a1c2c", "y": "#ffcd75", "r": "#b13e53"})
pixel_paint(color="#29adff", rect=[0, 14, 16, 2])        # cells, not pixels
pixel_paint(color="#ffffff", ellipse=[10, 0, 6, 4], filled=false)
set_pixels(palette={"y": "#a7f070"})                     # palette swap: every "y" cell changes
preview(layer="Pixel art", grid=true)                    # cells numbered on the image
```

| Tool | What it does |
|---|---|
| `add_pixel_layer` | a grid of `width` × `height` cells, each `cell` document px (default: as big as fits, centered). `rows` + `palette` draw it at once; `source=<layer>` pixelates a photo into `colors` colors |
| `pixel_draw` | pastes ASCII art at cell `x, y`; `over=true` keeps what is under the empty cells (a sprite on a scene) |
| `pixel_paint` | `cells`, `line` (no gaps), `rect`, `ellipse` (`filled=false` = 1-cell outline), `flood` (bucket), `replace` (recolor); `color="transparent"` erases |
| `pixel_read` | the grid back as text, the palette and how many cells use each color |
| `set_pixels` | add or cut cells without scaling the art (`anchor`), change the cell size, edit the palette, `clear` |

The cells are rendered without interpolation, so they stay sharp at any zoom and in the export; a
whole-number `cell` gives exact squares. In the editor, the grid button in the layer panel adds a
pixel layer: with it selected, brush and eraser paint whole cells over a visible grid, and the
palette in the properties recolors the art.

## The web interface

```
┌──────────────────────────────────────────────────────────────────────┐
│ New · Open · Save · ↶↷ · Import · Web · Generate · Auto enhance · …  │
│ tool options (brush size, text, selection actions…)                  │
├────┬──────────────────────────────────────────┬──────────────────────┤
│ ✥  │                                          │ Layers | Looks | AI  │
│ ⬚  │              canvas                      │  layer stack         │
│ ◯  │      (server-rendered, exact)            │  properties, mask,   │
│ ✂  │                                          │  effects, AI buttons │
│ ✎  │                                          │                      │
└────┴──────────────────────────────────────────┴──────────────────────┘
```

- **Tools:** move/resize (V), rectangle (M) and ellipse (L) selection, crop (C), brush (B),
  eraser (E), clone stamp (S, Alt+click the source, *Heal* for the healing brush), spot healing
  brush (J), text (T), shapes (U), pan (H). Brush and eraser can paint on a layer's mask (hide /
  reveal), also to refine an AI cut-out. On a pixel layer they paint whole cells. With a selection: *mask layer*, *remove object*,
  *generative fill*, *edit area with AI*, *describe*, *crop to selection*.
- **Layers:** groups (pass-through or isolated, with their own opacity, blend, mask and effects),
  clipping masks, visibility, lock, rename (double click), drag to reorder or into a group,
  duplicate, merge down, opacity and all 27 Photoshop blend modes. Image, text, shape,
  fill/gradient, paint, pixel art, adjustment and group layers.
- **AI:** generate, generative fill, edit with AI (image-to-image, with strength), expand canvas,
  describe (image-to-text), upscale, remove background — each lets you pick local or an online
  model. *AI models* holds the API keys (on this computer only, `~/.pedit/ai_api.json`) and which
  model does what; *Auto* uses an online service only if you made it the default.
- **Looks:** cinematic, black & white, warm, cool, faded film, vivid, matte, vintage, dramatic,
  clean portrait — each one an editable chain of filters.
- **Looks of your own:** select a layer with filters and *Save as my look*; it shows up (pink border)
  in every document and deletes with ✕.
- **Versions:** save a named version, compare it with the current image, go back (Ctrl+Z undoes it).
- **Assistant:** Claude Code or OpenAI Codex (the CLI on your computer, with your subscription: no
  key), Anthropic with a key, or any
  OpenAI-compatible service (OpenAI, Gemini, OpenRouter, Ollama, LM Studio…). Point at an area
  (`+ area`) or a layer (`+ layer`) and refer to it in words. Exports always ask you first.
  The pill at the top switches model and effort in one click; the brain icon opens the memory it
  keeps across documents. In settings, choose what it may use: only the editor, also your skills,
  MCP servers, plugins and Chrome, or full access to the computer (Claude Code or Codex). Each
  document keeps its own conversation.
- **By hand:** drag a layer and it moves live, snapping to edges and centers (Ctrl: no snap, Shift:
  straight, Alt: drag a copy). Eight handles resize, the round one rotates. Shift+click or drag on
  the empty area to select several layers and move them together. Double click a text to edit it on
  the image. **Right click**, on the image or in the layer list, opens the menu.
- **Images from anywhere:** the *Web* button, or drop / paste (Ctrl+V) an image, a file or a link.
- **Shortcuts:** press `?` for the full list. Ctrl+Z/Y, Ctrl+C/X/V, Ctrl+J duplicate, Ctrl+A,
  Ctrl+G group, Ctrl+] / Ctrl+[ order, arrows to nudge (Shift: 10 px), Del, Ctrl+S, Ctrl+Shift+E
  export, 0 fit, 1 = 100%, Ctrl+wheel zoom, Space+drag pan.

## Command line

```bash
pedit new poster.json --preset instagram_post
pedit add poster.json photo.jpg --fit cover
pedit text poster.json "SUMMER SALE" --size 140 --bold --align center-bottom
pedit enhance poster.json
pedit look poster.json warm
pedit cutout poster.json <layer-id>          # needs the ai extra
pedit export poster.json poster.jpg --quality 90
pedit review poster.json
pedit effects -v | pedit looks | pedit doctor | pedit ui
```

## Optional extras

| Extra | What it adds |
|---|---|
| `ai` | `rembg` + `onnxruntime` (background removal, models downloaded on first use) and OpenCV (better object removal) |
| `chat` | `anthropic` — the assistant with an Anthropic API key (other engines need nothing) |
| ComfyUI | not a pip package: run it locally (default `127.0.0.1:8188`) and `generate_image`, `edit_image`, `inpaint(prompt=…)`, `expand_canvas` and model `upscale` light up. `comfy_settings` picks the URL, checkpoint and upscaler. |
| Online models | no package either: paste an API key in *AI models* (or set `OPENAI_API_KEY`, `GEMINI_API_KEY`, `STABILITY_API_KEY`, `OPENROUTER_API_KEY`, `REPLICATE_API_TOKEN`, `ANTHROPIC_API_KEY`) and pass `backend=<service>` — or make one the default for `auto`. A Brave Search key (`BRAVE_API_KEY`, free plan) widens the web tools to the whole web. |

## FAQ

**Is pedit a free alternative to Photoshop or GIMP?**
It is a free, MIT-licensed layered raster editor with the core of both: layers and layer groups,
masks, clipping masks, adjustment layers, 27 blend modes, filters, layer styles, brush, clone stamp,
healing brush, text and shapes. It does not try to replace every feature (no CMYK, no 16-bit, no PSD
yet); its focus is non-destructive editing that both you and an AI agent can drive.

**Can I use generative fill and AI image generation without a GPU?**
Yes. Paste an API key for OpenAI (GPT Image), Google Gemini (Nano Banana), Stability AI, Replicate
(FLUX) or OpenRouter in *AI models*. With a GPU you can run everything locally through ComfyUI. Object
removal, spot healing and background removal also work offline on the CPU.

**Does it describe images (image-to-text)?**
Yes: `describe_image` / *Describe* uses a vision model — Gemini, OpenAI, Claude, OpenRouter or a local
Ollama model — to caption a picture, a layer or an area, or to answer a question about it.

**Which AI agents can edit images with pedit?**
Any MCP client: Claude Code, Claude Desktop, Cursor, OpenAI Codex, VS Code, and the built-in assistant
(Claude, OpenAI, Gemini, OpenRouter, Ollama, LM Studio). The agent gets 83 tools and sees the real
rendered result with `preview`.

**Is my API key safe?**
Keys stay on your computer in `~/.pedit/ai_api.json` (or environment variables). They are never written
into documents and never passed through the MCP tools.

## How it works

```
backend/pedit/
  model.py      document (dataclass ↔ JSON): layers, masks, effects, assets
  effects.py    filter and layer-style registry: params, validation, numpy kernels
  render.py     document → pixels (W3C blend modes, masks, styles), export
  store.py      every edit + undo/redo + atomic save — the only way to change a document
  pixelart.py   pixel-art grids: rows of characters + palette, lines, shapes, flood fill, pixelate
  ai.py         background removal, fill, generation, image-to-image, upscale (with fallbacks)
  cloud.py      online image models with the user's API key (OpenAI, Gemini, Stability, …)
  web.py        web search (Wikipedia, Brave), image search (Openverse, Wikimedia, Brave), page reading, safe download
  comfy.py      minimal ComfyUI client (txt2img, inpaint, upscale workflows)
  analyze.py    measurements and document review
  mcp_server.py MCP tools        api.py  REST/WebSocket for the UI
  chat.py/llm.py the in-app assistant (its tools are the MCP tools)
frontend/       React + Vite UI
tests/          pixel-level tests of every effect, blend mode, mask and operation
```

**One source of truth:** the UI, the assistant and the MCP agent all call methods of `Store`.
Add an operation there first, then expose it.

## Tests

```bash
pytest                         # ~235 tests, ~30 s, no network, no models
cd frontend && npm run build && npm test
```

## Development

```bash
git clone https://github.com/metiutek/editorimage-ai && cd editorimage-ai
python scripts/setup.py --venv        # deps, UI build, MCP registration, doctor, tests
```

Code and comments are in Italian (project convention); everything a user reads is in English.
See [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT — see [LICENSE](LICENSE).

---

Created by [Mattia Cibin (Metiu)](https://metiu.xyz/) — independent developer from Italy.
