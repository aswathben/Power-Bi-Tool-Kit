"""Shared representation for toolkit guides and downloadable notebooks."""
from dataclasses import dataclass
import json

POWER = "Power BI"
FABRIC = "Fabric"


@dataclass(frozen=True)
class Skill:
    area: str
    title: str
    goal: str
    page: str | None
    tool: str
    steps: tuple[str, ...]
    result: str
    topic: str = ""
    example: str = ""

    @property
    def slug(self):
        return self.title.lower().replace(" ", "-") if self.example else self.page.replace("_", "-")

    @property
    def guidance(self):
        if self.page is None:
            return f"Run the example in {self.tool}. The checks use synthetic data."
        if self.topic in ("PBIR", "PBIP", "TMDL"):
            return "This excerpt illustrates part of a project. Work on a copy and validate it in Power BI Desktop."
        return "Adapt this example to your model. Validate it in Power BI Desktop."

    def instructions(self):
        steps = "\n".join(f"{i}. {step}" for i, step in enumerate(self.steps, 1))
        intro = f"Open **{self.tool}** in Power BI Tool KIT. " if self.page else ""
        return (f"# {self.title}\n\n{intro}{self.goal}\n\n{steps}\n\n"
                f"**Deliverable** — {self.result}\n")

    def markdown(self):
        sample = ""
        if self.example:
            language = "python" if self.page is None else ""
            sample = f"\n{self.guidance}\n\n```{language}\n{self.example}\n```\n"
        return (f"---\nname: {self.slug}\ndescription: {self.goal}\n---\n\n"
                f"{self.instructions()}\nUse only authorised inputs. Report any missing evidence.\n{sample}")

    def notebook(self):
        if self.page is not None:
            raise ValueError("Only notebook skills provide executable cells")
        return json.dumps({
            "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"language_info": {"name": "python"}},
            "cells": [
                {"id": "guide", "cell_type": "markdown", "metadata": {},
                 "source": self.instructions() + "\n" + self.guidance},
                {"id": "example", "cell_type": "code", "metadata": {},
                 "execution_count": None, "outputs": [], "source": self.example},
            ],
        }, ensure_ascii=False, indent=2).encode("utf-8")
