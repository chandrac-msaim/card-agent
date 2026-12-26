"""Skills: playbooks the agent loads only when it needs them."""
from pathlib import Path

from langchain_core.tools import tool

SKILLS = Path(__file__).parent / "skills"


def read_skill(file: Path) -> tuple[str, str, str]:
    """Split a SKILL.md into its name, description and instructions."""
    _, header, body = file.read_text(encoding="utf-8").split("---", 2)
    fields = dict(line.split(":", 1) for line in header.strip().splitlines())
    return fields["name"].strip(), fields["description"].strip(), body.strip()


ALL = {name: (description, body)
       for name, description, body in map(read_skill, sorted(SKILLS.glob("*/SKILL.md")))}


def catalog() -> str:
    """The short list that is always in the prompt: names and descriptions only."""
    return "\n".join(f"- {name}: {description}" for name, (description, _) in ALL.items())


@tool
def load_skill(name: str) -> str:
    """Load the step-by-step instructions of one skill, by its exact name."""
    if name not in ALL:
        return f"No such skill. Choose one of: {', '.join(ALL)}"
    return ALL[name][1]
