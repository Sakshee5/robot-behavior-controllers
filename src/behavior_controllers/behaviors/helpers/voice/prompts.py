"""Paired profile instructions for Live and Realtime voice sessions."""

from pathlib import Path


def prompt_sets(root):
    return {folder.name: folder for folder in root.iterdir()
            if folder.is_dir() and all((folder / name).is_file()
                                       for name in ("interaction.md", "delegation.md"))}


PROMPT_SETS = prompt_sets(Path(__file__).with_name("prompts"))


def instructions(prompt_set, name):
    return (PROMPT_SETS[prompt_set] / name).read_text(encoding="utf-8").strip()
