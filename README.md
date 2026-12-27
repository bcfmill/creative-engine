# Creative Engine

Give a coding assistant a brief, a few photographs and observations from websites you admire. Creative Engine helps it explore different compositions, build one self-contained page and check what actually happens when someone scrolls, taps or uses a keyboard.

![A pale fox on lilac beside the single word Closer?](docs/opening.jpg)

In the [wildlife example](examples/fox/), the reader scrolls toward an animal. The photograph gets smaller. The space that opens up makes room for a reminder to stay on the trail. [See the phone view](docs/mobile.jpg) and [the ending](docs/exit.jpg).

## Run the example locally

Use a fresh checkout, Python 3.11+ and a terminal. On macOS or Linux run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m playwright install chromium
python tools/replay.py
```

On Windows use `py -m venv .venv` and activate with `.venv\Scripts\Activate.ps1`. On a minimal Linux host use `python -m playwright install --with-deps chromium`.

Open the printed file URL. The demo replays an included, edited example using local files. It does not call a model. The initial install downloads packages and Chromium. Each replay uses a new temporary folder. A failed check exits with an error, preserving the preview and report.

## Design with your own assistant

Point your assistant at [the skill](skills/creative-engine/SKILL.md), or use this prompt in your editor.

> Read skills/creative-engine/SKILL.md. Ask me in chat what a visitor should learn or do. Help me prepare an original photo story using my approved materials. Explore three ideas and choose one. Use the local studio commands and show me the desktop and phone evidence.

The assistant can be local, hosted, visual or text-only. It needs a way to exchange text files and run commands, directly or through a human. Your assistant's own service terms and costs still apply. A text-only assistant receives measured geometry and contrast. It cannot see expressions, image quality or a badly chosen crop through those measurements alone.

### How the files fit together

Copy the structure of [commission.json](examples/fox/commission.json) into a new folder. Keep each credited image inside that folder. An observation describes a relationship you actually saw, how it changes on a phone and a limitation. The engine does not scrape URLs. It omits the dedicated URL and file path fields from model-facing materials.

```sh
creative-engine studio prepare --commission examples/fox/commission.json --work work/first
# The assistant reads DIRECTION.md and materials.json and writes work/first/directions.json.
creative-engine studio direct --commission examples/fox/commission.json --work work/first
# The assistant reads BUILD.md and writes work/first/source.html.
creative-engine studio check --commission examples/fox/commission.json --work work/first
```

Inspect the printed report. Change the source and repeat check as needed. Each attempt saves its own version, including a source snapshot, a preview and evidence. Only a passing attempt gets an index.html in that version. Keep the output with its embedded attributions.

For a different take, supply `--against path/to/previous/layout.json` during prepare with a fresh work directory. The assistant receives normalized title and photograph boxes. A close match is flagged for recomposition. Use this option only when you want a different opening. It cannot identify every visual similarity.

## What gets checked

- Six viewport widths from 320 to 1440 pixels, plus a landscape view. The audit samples layout, text contrast, ornamental top strips, overflow, broken images and fragment destinations.
- Reversible scroll motion on a visible marked layer, plus a reduced-motion pass. A built-in native scroll driver is optional. Use `data-track` on a stationary section and `data-motion` on a descendant whose CSS responds to `--progress`.
- Reader journeys, pointer, touch and keyboard behavior where supported. Supply additional journeys using `creative-engine check-composition PAGE --journeys FILE` for interactions that need explicit assertions.
- Independent records of browser errors and creative critique. Technical checks alone cannot decide which page feels more original or whether an audience understands it.

[Architecture and limits](docs/architecture.md) · [Benchmark protocol](docs/benchmark.md) · [Contributing](CONTRIBUTING.md) · [Safe operation](SECURITY.md)

## Optional paid automation

For a model that should direct, write and critique its own work, install `python -m pip install -e ".[api]"`. Run `creative-engine web-models` to see configured profiles and key names. A listed profile does not establish live availability. Verify the provider's model access, prices and supported settings before paying. Use one explicit provider and a new output directory.

```sh
creative-engine web-auto --commission examples/fox/commission.json --output runs/fox --provider luna --max-usd 0.25 --text-only
```

This command can incur charges. The cap uses a local rate table and per-call reservations. It cannot enforce a provider-side spending limit. Use provider billing controls as well. The chosen provider receives text and code. Omitting `--text-only` may also send photos and screenshots. Read receipt.json for the recorded cost and outcome. A run can end with needs_review and no accepted page.

## License

Original code and documentation are under the [MIT license](LICENSE). [Third-party notices](THIRD_PARTY.md) cover fonts, photographs and acknowledgements. Use only media you have permission to distribute.
