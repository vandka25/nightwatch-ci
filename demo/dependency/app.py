"""Small report printer. Uses rich for colour when it is installed."""

from rich import print as rprint


def shout(message):
    rprint(f"[bold]{message}[/bold]")
    return message.upper()
