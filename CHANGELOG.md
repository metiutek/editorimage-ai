# Registro delle modifiche

Le voci più recenti stanno in cima.

## Non ancora rilasciato

### Documentazione
- **Nuovo promo** (`docs/promo.gif`): livelli, varianti e interfaccia sono render e catture veri di pedit.
- **Pagina del progetto** in `docs/` (GitHub Pages), con dati strutturati, `llms.txt` e sitemap.
- README: esempi di richieste, configurazione per Claude Code, Codex, Cursor, Claude Desktop e VS Code
  (che usano formati diversi), indirizzi assoluti cosi' immagini e link funzionano anche su PyPI.

### Corretto
- **Scontorno rotto nelle installazioni nuove** di `pedit-mcp[ai]`: arrivava una beta di `numba`
  incompatibile con il `numpy` piu' recente. L'extra `ai` ora chiede `numba>=0.65`.
- Un testo centrato su piu' righe faceva cadere il render.
- **File browser su Windows con un disco illeggibile** (#1): un'unita' con un file system
  che Windows non riconosce (WinError 1005) faceva rispondere 500 a `/api/browse` fino a Python 3.13.
  Le unita' si controllano con `os.path.exists`, che in quel caso risponde False.
- Un'ombra tutta fuori dalla tela faceva cadere il render.
- Una modifica rifiutata cancellava il "ripeti"; indici fuori intervallo facevano danni in silenzio;
  gli effetti delle regolazioni dentro i gruppi non si toglievano.
- Modifiche contemporanee (browser, chat, agente MCP) si pestavano: `Store` ora ha un lucchetto.
- Una domanda all'utente a browser chiuso, o un assistente interrotto, lasciavano il lavoro appeso.
- `/ws` accetta solo pagine servite da questo computer.
- La prima apertura della pagina aspettava secondi l'import di `anthropic`.

### Aggiunto
- **OpenAI Codex come motore dell'assistente**: usa il `codex` installato e il suo accesso (nessuna
  chiave), con gli stessi strumenti, i livelli d'accesso, il modello e lo sforzo. `PEDIT_CODEX` indica
  un eseguibile diverso.
- **Modifica a mano**: anteprima dal vivo mentre si trascina, otto maniglie, rotazione, aggancio a
  bordi e centri, selezione multipla, testo scritto direttamente sull'immagine.
- **Menu del tasto destro** su tela ed elenco dei livelli, **scorciatoie** complete (`?` le elenca),
  taglia / copia / incolla di livelli anche fra documenti, incolla e trascina di immagini, file e link.
- **Web**: piu' immagini senza chiudere la finestra, "More results"; crea il documento se manca.
- `nudge_layers`: sposta insieme piu' livelli, gruppi e pennellate.
- **`pedit update`** (o `pedit upgrade`): con l'installazione dalla repo scarica le novita' e ricompila
  l'interfaccia solo se serve. Con quella da PyPI dice il comando da lanciare.
- **Pixel art**: livello `pixel`, una griglia di celle salvata come righe di caratteri piu' una
  tavolozza. Strumenti `add_pixel_layer` (anche da `rows`/`palette`, o `source=<livello>` per
  pixelare una foto in pochi colori), `pixel_draw` (incolla ASCII art, `over` per gli sprite),
  `pixel_paint` (celle, linee, rettangoli, ellissi, secchiello, sostituzione), `pixel_read`
  (la griglia come testo) e `set_pixels` (celle, grandezza, tavolozza che ricolora tutto).
  `preview(layer=<pixel>, grid=true)` numera le celle. Nell'editor: pulsante nel pannello livelli,
  pennello e gomma che dipingono celle intere con la griglia sopra, tavolozza nelle proprieta'.
- **Memoria fra i documenti** in `~/.pedit/MEMORIA.md`: `remember`, `forget`, `memory` da MCP e
  dalla chat; `project_create`/`project_open` la restituiscono, l'assistente la riceve nel
  contesto, la UI la mostra e la fa modificare (icona nella scheda Assistant).
- **Cronologia delle chat**: ogni conversazione si salva in `~/.pedit/chat/` a ogni turno, anche
  per una foto aperta e mai salvata come documento. Riaprendo il documento (o la stessa foto) torna
  l'ultima conversazione (sessione di Claude Code, cronologia dei modelli via API, oppure la
  conversazione come testo se il modello e' cambiato); "New conversation" archivia quella di prima
  invece di cancellarla, e l'icona dell'orologio nella chat le elenca, le cerca, le riapre e le
  elimina. Cambiare scheda non interrompe piu' la chat. Le chat in `<documento>.chat.json` delle
  versioni di prima entrano nell'archivio da sole.
- **File nella chat**: `@` apre l'elenco dei file della cartella del documento (frecce, Invio,
  sottocartelle) e li allega come riferimento; `+ file`, trascinare o incollare fanno lo stesso.
- **Finestra di file del sistema** per Open, Import, Save e i percorsi di New/Export (`finestre.py`,
  tkinter in un processo a parte, percorsi veri). Dove manca, Import usa il selettore del browser.
- **`ask_user`**: domande con opzioni da cliccare nell'editor, al posto delle scelte prese a caso.
  Anche la conferma dell'export passa da qui.
- **Skill, server MCP, plugin e browser dell'utente nell'assistente**: tre livelli d'accesso nelle
  impostazioni (solo editor / editor + skill e server MCP / accesso completo). Con Claude Code la
  sua configurazione, `--chrome`, modalita' `auto`; con i modelli via API pedit fa da client verso
  i server MCP di Claude Code, Claude Desktop e `~/.pedit/mcp.json`, piu' le skill come `use_skill`.
- **Modello e sforzo in un clic** dalla pastiglia in cima alla chat (`--effort` per Claude Code,
  `output_config.effort` per Claude via API). Fra i modelli c'e' anche `fable`.
- **Versioni del documento**: `snapshot`, `snapshots`, `restore_snapshot`, `delete_snapshot`,
  `compare_versions` (livelli cambiati e percentuale di pixel, o le due versioni affiancate) e la
  scheda *Versions* nella UI.
- **Look personali**: `create_look` (dai filtri di un livello o da una lista), `delete_look`;
  compaiono in `list_looks`, nella scheda *Looks* e si applicano con `apply_look` in ogni documento.
- `system_info`: versione, extra installati, ComfyUI, dove stanno memoria e impostazioni.

### Cambiato
- **Render molto piu' veloce**: lavora a tessere solo dove serve, su piu' thread, e riusa i livelli e
  il composito che non sono cambiati. Spostare un testo su una foto grande passa da circa 5,6 s a
  0,16 s per anteprima.
- Un'immagine importata da' al livello il nome del file, senza prefisso casuale.
- L'assistente via API si fermava dopo 16 giri: un fotomontaggio ne vuole di piu' (ora 80).
- Le modifiche dell'assistente in chat passano sotto lo stesso lucchetto della UI; domande,
  anteprime e ricerche restano fuori.
