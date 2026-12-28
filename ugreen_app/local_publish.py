"""Publish a staged local file without replacing an existing destination."""
import os


def publish_new_file(staged: str, destination: str) -> None:
    """Atomically publish a file, failing if the destination already exists."""
    if os.name == "nt":
        os.rename(staged, destination)
    else:
        os.link(staged, destination)
