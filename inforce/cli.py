import typer

app = typer.Typer(
    help="inforce: which RBI rules are in force on a given date.", no_args_is_help=True
)
models_app = typer.Typer(help="Pinned retrieval models (models.lock.json).", no_args_is_help=True)
app.add_typer(models_app, name="models")


@app.command()
def version() -> None:
    """Print the version."""
    from inforce import __version__

    typer.echo(__version__)


@models_app.command("fetch")
def models_fetch(
    dest: str = typer.Option(".models", help="Destination folder."),
    variants: bool = typer.Option(False, help="Also fetch the spike's other ONNX dtypes."),
) -> None:
    """Download the pinned model files and check their sha256."""
    from inforce import models_lock

    paths = models_lock.fetch(dest=dest, variants=variants)
    typer.echo(f"{len(paths)} files ok")
