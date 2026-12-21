import typer

app = typer.Typer(help="inforce: which RBI rules are in force on a given date.", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the version."""
    from inforce import __version__

    typer.echo(__version__)
