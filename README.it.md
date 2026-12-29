<p align="center"><img src="https://raw.githubusercontent.com/metiutek/editorimage-ai/main/frontend/public/logo.svg" alt="logo pedit" width="96"/></p>

<h1 align="center">pedit — editor di immagini open source con IA, da guidare a parole (MCP)</h1>

<p align="center">
  <strong>Un editor di foto a livelli gratuito — un'alternativa a Photoshop e GIMP — che un agente IA puo' usare al posto tuo.</strong><br/>
  Livelli, gruppi, maschere, maschere di ritaglio, 27 metodi di fusione, livelli di regolazione, timbro clone e pennello correttivo, pixel art,
  piu' riempimento ed espansione generativi, image-to-image, generazione da testo, scontorno e upscale —
  in locale o con la tua API key di OpenAI, Gemini, Stability AI, Replicate o OpenRouter.
</p>

<p align="center">
  <a href="https://metiutek.github.io/editorimage-ai/"><img src="https://raw.githubusercontent.com/metiutek/editorimage-ai/main/docs/promo.gif" alt="Demo di pedit: la foto di una volpe diventa un poster con una frase — scontorno, sfondo, forma, titolo dietro al soggetto, revisione, poi una correzione a mano col mouse e Ctrl+Z" width="820"/></a>
</p>

Hai una foto e ti serve un poster. A mano sono venti minuti di tracciati. Con pedit lo dici a parole —
*"scontorna la volpe, sfondo blu, cerchio rosa, un titolo enorme dietro"* — e lavora sui livelli veri
mentre guardi; puoi riprendere il mouse e correggere qualunque cosa in qualunque momento.
Funziona con **Claude Code, Cursor, Codex, VS Code** e qualunque client [Model Context Protocol](https://modelcontextprotocol.io).

> 🇬🇧 English: [README.md](https://github.com/metiutek/editorimage-ai/blob/main/README.md) · Sito: [metiutek.github.io/editorimage-ai](https://metiutek.github.io/editorimage-ai/) · Progetto gemello per il video: [editorvideo-ai (vedit)](https://github.com/metiutek/editorvideo-ai)

## Installazione — 3 passi

**1. Installa uv**, poi chiudi e riapri il terminale.

| Windows (PowerShell) | macOS | Linux |
|---|---|---|
| `winget install astral-sh.uv` | `brew install uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

**2. Installa pedit**

```bash
uv tool install "pedit-mcp[ai]"
```

`[ai]` aggiunge scontorno e rimozione oggetti in locale.

**3. Apri l'editor**

```bash
pedit ui
```

Si apre su <http://127.0.0.1:8770>. **Facoltativo — fai ritoccare a Claude Code:**
`claude mcp add pedit -- pedit-mcp`. Qualcosa non va? `pedit doctor` dice cosa manca.
Installato dalla repo? `pedit update` porta all'ultima versione.

---

## Cos'e'

Un editor di immagini normale: una tela, una pila di livelli, maschere, metodi di fusione,
livelli di regolazione, filtri, stili di livello, pennello, testo e forme.

La differenza: **tutto cio' che fai col mouse lo puo' fare anche un'IA a comando** — i
pulsanti, l'assistente interno e qualunque agente MCP chiamano le stesse identiche operazioni.
Niente e' solo-IA, niente e' solo-mouse. Invece di venti minuti di tracciati scrivi:

> *"Togli lo sfondo, mettila su un gradiente azzurro morbido, scaldala un po' e aggiungi il
> titolo in basso con un'ombra leggera."*

e i livelli compaiono nel pannello uno alla volta. Ombra sbagliata? Clic sul livello, sposti lo slider.

**Niente e' distruttivo.** Un filtro e' una voce negli effetti del livello, un look e' un
livello di regolazione, lo scontorno IA e' una *maschera*, la rimozione di un oggetto e' una
*toppa su un livello nuovo*. La foto non viene mai riscritta, e ogni passo si annulla con Ctrl+Z.

## Cosa puoi chiedere

| Dici | Cosa succede |
|---|---|
| *"Togli lo sfondo e mettila su un azzurro morbido"* | scontorno IA come maschera modificabile, con un livello di riempimento sotto |
| *"Togli il cestino da questa foto"* | rimozione dell'oggetto su un livello toppa nuovo; la foto non si tocca |
| *"Falla in 16:9, allunga il cielo"* | espansione generativa (outpainting) con ComfyUI o la tua API key |
| *"Scaldala e correggi l'esposizione"* | misura con `analyze_image`, corregge con livelli di regolazione |
| *"Metti il titolo dietro al soggetto"* | un livello di testo fra lo sfondo e lo scontorno |
| *"Ora una storia Instagram e un banner"* | stessi livelli, tele di altre misure |
| *"Disegna un fungo in pixel art 16×16"* | un livello pixel, cella per cella, che si ricolora cambiando la tavolozza |

## Cosa lo fa funzionare

| | |
|---|---|
| **Un agente modifica davvero** | 83 strumenti MCP che sono le *stesse* operazioni dei pulsanti: livelli e gruppi, maschere di ritaglio, maschere dipinte, trasformazioni, 33 filtri e stili, 27 metodi di fusione, look, timbro clone, pixel art, ritaglio, ridimensionamento, IA, ricerca sul web, export. |
| **Pixel art, cella per cella** | Un livello pixel e' una griglia di celle salvata come testo: `add_pixel_layer(rows=["..aa..", ".abba."], palette={…})` disegna uno sprite in un colpo, `pixel_paint` colora celle, linee, rettangoli, ellissi e riempimenti a secchiello, `pixel_read` restituisce la griglia come ASCII art cosi' l'agente controlla cio' che ha disegnato, e `preview(layer=…, grid=true)` numera le celle. `source=<livello>` riduce una foto a pochi colori; cambiare una voce della tavolozza ricolora tutto lo sprite. Nell'editor il pennello dipinge celle intere. |
| **L'agente vede cosa ha fatto** | `preview` restituisce l'immagine renderizzata vera (con griglia di coordinate, o ingrandita su un riquadro). `analyze_image` misura esposizione, pixel bruciati, dominante, nitidezza. |
| **Controlla il proprio lavoro** | `review_image` segnala testi tagliati o illeggibili sullo sfondo, livelli fuori tela, alte luci bruciate, immagini ingrandite — ognuno con lo strumento che lo sistema. |
| **IA in locale, o in rete con la tua chiave** | Scontorno (rembg/ONNX), rimozione oggetti e pennello correttivo al volo (OpenCV o ripiego numpy) e — con [ComfyUI](https://github.com/comfyanonymous/ComfyUI) o un servizio in rete — generazione da testo, image-to-image, riempimento ed espansione generativi, upscale con modello. Servizi con la tua API key: OpenAI (GPT Image), Google Gemini (Nano Banana), Stability AI, OpenRouter, Replicate (FLUX…), qualunque endpoint compatibile OpenAI; image-to-text con Gemini, OpenAI, Claude o un modello di visione locale di Ollama. |
| **Anche il web** | `search_images` cerca foto con licenza libera su Openverse e Wikimedia Commons (senza chiave) — o ovunque con la tua chiave Brave Search — e mostra all'agente i provini numerati; `add_image(url=…)` scarica quella scelta in un livello e ne ricorda indirizzo, licenza e autore. `web_search` cerca informazioni (Wikipedia senza chiave, tutto il web con Brave) e `read_webpage` legge una pagina qualunque e ne elenca le immagini. Il pulsante **Web** fa lo stesso a mano. Solo indirizzi pubblici http(s), con un tetto alla dimensione. |
| **Si ricorda di te, e chiede** | `remember` tiene le tue preferenze (misure abituali, colori e font di marca, look che ami o odi) in `~/.pedit/MEMORIA.md`, e ogni documento nuovo parte da li'. `ask_user` mostra nell'editor domande con opzioni da cliccare per le scelte che spettano a te, e ogni export aspetta il tuo si'. Ogni conversazione resta in `~/.pedit/chat/`, anche per una foto mai salvata: riaprendo il documento l'assistente sa dove eravate rimasti, o riprendi qualunque chat dalla cronologia. Scrivi `@` nella chat per menzionare un file. |
| **Versioni e look tuoi** | `snapshot` tiene una versione nominata prima di provare un'altra strada; `compare_versions` dice quali livelli sono cambiati e quanta parte dell'immagine (o le mostra affiancate); `restore_snapshot` torna indietro, con undo. `create_look` trasforma i filtri di un livello in un look tuo, da usare in ogni documento. |
| **Stesso documento, stessi pixel** | Il documento e' un file JSON e il render ne e' una funzione pura: anteprima, immagine dell'agente e file esportato escono dallo stesso codice. |

## Guidarlo da un agente (MCP)

L'editor aperto **e'** un server MCP su `http://127.0.0.1:8770/mcp/`: un agente collegato li'
lavora sul documento che vedi nel browser, dal vivo.

```bash
claude mcp add --transport http pedit-live http://127.0.0.1:8770/mcp/
```

### Con Claude Code, Cursor, Codex o VS Code

Il server stdio e' per gli agenti che partono senza interfaccia. Serve solo [uv](https://docs.astral.sh/uv/):

```bash
claude mcp add pedit -- uvx pedit-mcp     # Claude Code
codex mcp add pedit -- uvx pedit-mcp      # Codex
```

**Cursor** (`~/.cursor/mcp.json`) e **Claude Desktop** (`claude_desktop_config.json`):
`{ "mcpServers": { "pedit": { "command": "uvx", "args": ["pedit-mcp"] } } }`

**VS Code** (`.vscode/mcp.json`): `{ "servers": { "pedit": { "command": "uvx", "args": ["pedit-mcp"] } } }`

Per lo scontorno in locale usa `uvx --from "pedit-mcp[ai]" pedit-mcp` al posto di `uvx pedit-mcp`.

Flusso tipico: `project_create / project_open(foto) → [search_images →] add_image / add_text → analyze_image →
auto_enhance / add_adjustment → apply_look → remove_background / set_mask / inpaint → preview →
review_image → export_image`; per la pixel art `add_pixel_layer → pixel_draw / pixel_paint → pixel_read`.
`batch` applica tante modifiche in una chiamata atomica con un solo
undo. Le regole di ritocco viaggiano nelle istruzioni del server.

## Pixel art

Un livello pixel e' una griglia di celle salvata come testo: una stringa per riga, un carattere per
cella, e una tavolozza che dice il colore di ogni carattere (`.` e' una cella vuota). L'agente la
scrive come ASCII art e la rilegge con `pixel_read`, senza indovinare le celle dai pixel.

```text
add_pixel_layer(width=16, height=16,
                rows=["....kkkk....",
                      "...kyyyyk...",
                      "..kyykkyyk..",
                      "..kyyyyyyk..",
                      "...kyrryk...",
                      "....kkkk...."],
                palette={"k": "#1a1c2c", "y": "#ffcd75", "r": "#b13e53"})
pixel_paint(color="#29adff", rect=[0, 14, 16, 2])        # celle, non pixel
pixel_paint(color="#ffffff", ellipse=[10, 0, 6, 4], filled=false)
set_pixels(palette={"y": "#a7f070"})                     # cambio di tavolozza: cambiano tutte le "y"
preview(layer="Pixel art", grid=true)                    # celle numerate sull'immagine
```

| Strumento | Cosa fa |
|---|---|
| `add_pixel_layer` | una griglia di `width` × `height` celle, ognuna di `cell` pixel del documento (predefinito: grandi quanto basta per stare nella tela, centrate). `rows` + `palette` la disegnano subito; `source=<livello>` riduce una foto a `colors` colori |
| `pixel_draw` | incolla ASCII art nella cella `x, y`; `over=true` lascia cio' che sta sotto le celle vuote (uno sprite su una scena) |
| `pixel_paint` | `cells`, `line` (senza buchi), `rect`, `ellipse` (`filled=false` = contorno di una cella), `flood` (secchiello), `replace` (ricolora); `color="transparent"` cancella |
| `pixel_read` | la griglia come testo, la tavolozza e quante celle usano ogni colore |
| `set_pixels` | aggiunge o toglie celle senza scalare il disegno (`anchor`), cambia la grandezza delle celle, modifica la tavolozza, `clear` |

Le celle si disegnano senza interpolare: restano nette a qualunque zoom e nell'export; con `cell`
intero i quadratini sono esatti. Nell'editor il pulsante a griglia nel pannello livelli aggiunge un
livello pixel: con il livello selezionato pennello e gomma dipingono celle intere sopra una griglia
visibile, e la tavolozza nelle proprieta' ricolora il disegno.

## L'interfaccia

<p align="center"><img src="https://raw.githubusercontent.com/metiutek/editorimage-ai/main/docs/pedit-editor.webp" alt="Editor web di pedit: tela con un poster a livelli, pannello dei livelli, trasformazioni e fusione" width="820"/></p>

- **A mano:** trascini un livello e si muove dal vivo, agganciandosi a bordi e centri (Ctrl: senza
  aggancio, Maiusc: dritto, Alt: trascina una copia). Otto maniglie ridimensionano, quella tonda
  ruota. Maiusc+clic, o un riquadro tirato sul vuoto, seleziona piu' livelli da spostare insieme.
  Doppio clic su un testo per scriverci sopra. **Tasto destro**, sull'immagine o nell'elenco dei
  livelli, apre il menu.
- **Immagini da ovunque:** pulsante *Web*, oppure trascini o incolli (Ctrl+V) un'immagine, un file o
  un link.
- **Scorciatoie:** `?` mostra l'elenco completo. Ctrl+Z/Y, Ctrl+C/X/V, Ctrl+J duplica, Ctrl+A,
  Ctrl+G raggruppa, Ctrl+] / Ctrl+[ ordine, frecce (Maiusc: 10 px), Canc, Ctrl+S, Ctrl+Maiusc+E
  esporta, 0 adatta, 1 = 100%, Ctrl+rotella zoom, Spazio+trascina sposta la vista.
- **Assistente:** Claude Code o OpenAI Codex (il programma sul tuo computer, con il tuo abbonamento:
  nessuna chiave), Anthropic con una chiave, o qualunque servizio compatibile OpenAI.

## Riga di comando

```bash
pedit new poster.json --preset instagram_post
pedit add poster.json foto.jpg --fit cover
pedit text poster.json "SALDI" --size 140 --bold --align center-bottom
pedit enhance poster.json && pedit look poster.json warm
pedit export poster.json poster.jpg --quality 90
```

## Extra facoltativi

| Extra | Cosa aggiunge |
|---|---|
| `ai` | `rembg` + `onnxruntime` (scontorno, modelli scaricati al primo uso) e OpenCV (rimozione oggetti migliore) |
| `chat` | `anthropic` — l'assistente con una chiave Anthropic (gli altri motori non vogliono niente) |
| ComfyUI | non e' un pacchetto pip: avvialo in locale (`127.0.0.1:8188`) e si accendono `generate_image`, `edit_image`, `inpaint(prompt=…)`, `expand_canvas` e `upscale` con modello |
| Modelli in rete | nemmeno loro: incolla una API key in *AI models* (o `OPENAI_API_KEY`, `GEMINI_API_KEY`, `STABILITY_API_KEY`, `OPENROUTER_API_KEY`, `REPLICATE_API_TOKEN`, `ANTHROPIC_API_KEY`) e passa `backend=<servizio>`, oppure rendine uno il predefinito di `auto`. Una chiave Brave Search (`BRAVE_API_KEY`, piano gratuito) allarga gli strumenti web a tutto il web |

## Test e sviluppo

```bash
python scripts/setup.py --venv
pytest
cd frontend && npm run build && npm test
```

Codice e commenti in italiano; cio' che legge l'utente in inglese. Leggi [AGENTS.md](https://github.com/metiutek/editorimage-ai/blob/main/AGENTS.md).

## Licenza

MIT — vedi [LICENSE](https://github.com/metiutek/editorimage-ai/blob/main/LICENSE).

Foto della volpe nella demo: pubblico dominio (CC0), da [rawpixel](https://www.rawpixel.com/image/6061306/free-public-domain-cc0-photo).

---

Realizzato da [metiu.xyz](https://metiu.xyz/)
