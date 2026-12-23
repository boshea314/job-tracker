"""A letter draft as Claude returns it and as the app saves it."""

from dataclasses import dataclass, field


@dataclass
class Draft:
    salutation: str
    paragraphs: list[str]
    fact_ids: list[str] = field(default_factory=list)
    confirm: list[str] = field(default_factory=list)    # statements to check, with why
    questions: list[str] = field(default_factory=list)  # details needed from the user

    @property
    def body(self) -> str:
        return "\n\n".join(p.strip() for p in self.paragraphs if p.strip())

    @staticmethod
    def split(body: str) -> list[str]:
        return [p.strip() for p in body.replace("\r\n", "\n").split("\n\n") if p.strip()]
