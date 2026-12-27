"""Command-line entry points. Local commands never import a model SDK."""

from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(no_args_is_help=True)
BriefPath = Annotated[Path, typer.Option(exists=True, dir_okay=False, readable=True)]


@app.command("web-compose")
def web_compose(
    commission: BriefPath,
    output: Annotated[Path, typer.Option()],
    proposals: Path | None = None,
    pick: int | None = None,
    notes: str = "",
    max_usd: Annotated[float, typer.Option(min=0)] = 1.0,
) -> None:
    """Paid. Explore a commission or render one selected concept as an unverified draft."""
    from .domains.web.composition import run
    from .domains.web.v3.client import OpenAIV3Client, V3Budget

    run(
        commission,
        output,
        OpenAIV3Client(V3Budget(max_usd, 1, 0)),
        proposals=proposals,
        pick=pick,
        notes=notes,
    )
    typer.echo(output / ("concepts.json" if proposals is None else "draft.html"))


@app.command("check-composition")
def check_composition(html: Path, journeys: Path | None = None) -> None:
    """Run offline browser checks using the reader's actual tasks."""
    from pydantic import TypeAdapter

    from .domains.web.composition_check import Journey, verify_document

    steps = (
        TypeAdapter(list[Journey]).validate_json(journeys.read_bytes())
        if journeys
        else []
    )
    result = verify_document(html, steps)
    typer.echo(result.model_dump_json(indent=2))
    if not result.passed:
        raise typer.Exit(code=1)


@app.command("web-auto")
def web_auto(
    commission: BriefPath,
    output: Annotated[Path, typer.Option()],
    provider: Annotated[
        str,
        typer.Option(
            help="sol, terra, luna, anthropic, gemini, grok, deepseek or deepseek-pro"
        ),
    ],
    max_usd: Annotated[float, typer.Option(min=0)],
    text_only: bool = False,
) -> None:
    """Paid. One selected model directs, builds, critiques and repairs an offline site."""
    from .domains.web import automatic, providers
    from .domains.web.v3.client import V3Budget

    try:
        client = providers.connect(provider, V3Budget(max_usd, 17, 0))
        result = automatic.produce(client, commission, output, text_only=text_only)
    except Exception as exc:  # noqa: BLE001 - never echo upstream keys or bodies
        typer.echo(
            f"Stopped ({type(exc).__name__}). Check the provider key, input, output directory and ledger.",
            err=True,
        )
        raise typer.Exit(code=1) from None
    typer.echo(output / "receipt.json")
    if result["phase"] != "accepted":
        typer.echo("Needs review. No release file was written.", err=True)
        raise typer.Exit(code=1)
    typer.echo(output / "index.html")


@app.command("web-models")
def web_models() -> None:
    """Show available single-model profiles. Does not make paid calls or print secrets."""
    import os

    from dotenv import load_dotenv

    from .domains.web.providers import MODELS

    load_dotenv()
    for name, profile in MODELS.items():
        presence = (
            "present, unverified" if os.getenv(profile.key, "").strip() else "missing"
        )
        mode = "vision" if profile.vision else "text"
        typer.echo(f"{name:14} {profile.model:22} {mode:7} {profile.key} ({presence})")


@app.command("studio")
def studio_command(
    action: str,
    commission: BriefPath,
    work: Annotated[Path, typer.Option()],
    source: Path | None = None,
    against: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Prior layout.json to avoid repeating at prepare time.",
        ),
    ] = None,
) -> None:
    """Local bring-your-own-assistant workflow. No API key or model SDK needed."""
    from .domains.web import studio

    if against and action != "prepare":
        raise typer.BadParameter("Use --against at prepare time.")
    if action == "prepare":
        studio.prepare(commission, work, against)
        typer.echo(work / "DIRECTION.md")
    elif action == "direct":
        studio.direct(commission, work)
        typer.echo(work / "BUILD.md")
    elif action == "check":
        directory, result = studio.inspect_page(
            commission, work, source or work / "source.html"
        )
        typer.echo(directory / "report.json")
        if result["errors"]:
            for error in result["errors"]:
                typer.echo(error, err=True)
            raise typer.Exit(code=1)
        typer.echo(directory / "index.html")
    else:
        raise typer.BadParameter("Choose prepare, direct or check.")
