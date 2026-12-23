"""Combine a reusable prompt set with the instructions for each voice model."""

from pathlib import Path


def prompt_sets(root):
    return {folder.name: folder for folder in root.iterdir()
            if folder.is_dir() and all((folder / name).is_file()
                                       for name in ("interaction.md", "delegation.md"))}


PROMPT_SETS = prompt_sets(Path(__file__).with_name("prompts"))
SESSION_TEMPLATES = Path(__file__).with_name("session_templates")


class SessionPrompts:
    def __init__(self, tools):
        folder = PROMPT_SETS[tools.prompt_set]
        self.identity = tools.identity
        self.actions = ", ".join(tools.command_names) or "none"
        self.interaction = (folder / "interaction.md").read_text(encoding="utf-8").strip()
        self.delegation = (folder / "delegation.md").read_text(encoding="utf-8").strip()

    def render(self, template):
        text = (SESSION_TEMPLATES / template).read_text(encoding="utf-8").strip()
        return text.format(identity=self.identity, actions=self.actions,
                           interaction=self.interaction, delegation=self.delegation)
