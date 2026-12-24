"""What people type in, and what each agent must hand back."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, FiniteFloat, StringConstraints, model_validator

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Money(BaseModel):
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12)]
    today: FiniteFloat  # what you have if nobody agrees to anything
    target: FiniteFloat

    @model_validator(mode="after")
    def _differs(self):
        if self.today == self.target:
            raise ValueError("Your target must be different from where you are today.")
        return self

    def show(self, x: float) -> str:
        """12%, $1,800 or 3 days. The page formats amounts the same way."""
        n = f"{x:,.10g}"
        if self.unit in "$€£₹¥":
            return f"-{self.unit}{n[1:]}" if x < 0 else self.unit + n
        return n + self.unit if self.unit == "%" else f"{n} {self.unit}"


class Situation(BaseModel):
    you: Short
    them: Short
    goal: Text
    facts: list[Text] = Field(default=[], max_length=20)
    money: Money | None = None


class NewRun(Situation):
    rounds: Literal[0, 1, 2] = 2
    budget: float = Field(default=1.0, ge=0.5, le=50)


# --- agent outputs ---------------------------------------------------------------------------

Action = Literal["talk", "accept", "leave"]


class Secret(BaseModel):
    """What the other person is hiding. Only the reply and judge agents ever see it."""

    name: str
    mood: str
    pressure: str
    moved_by: str
    put_off_by: str
    knows: str  # what they walk in knowing; all they get to see about the rehearser


class Cast(BaseModel):
    people: list[Secret]


class Line(BaseModel):
    tactic: str
    say: str
    offer: float | None


class Openings(BaseModel):
    lines: list[Line]


class Move(BaseModel):
    """One turn from either side. `tactic` is a short label for the tree."""

    tactic: str
    say: str
    offer: float | None
    action: Action


class Review(BaseModel):
    turn: int
    lesson: str
    alternatives: list[Line]


class Feedback(BaseModel):
    """What the rehearser hears after practicing a talk themselves."""

    worked: str
    change: str
    turn: int
    say: str


class Verdict(BaseModel):
    score: int  # 0 to 100
    why: str


class Tip(BaseModel):
    say: str
    when: str
    warning: str | None = None


class Avoid(BaseModel):
    line: str
    what_happened: str


class Comeback(BaseModel):
    they_say: str
    you_say: str
    warning: str | None = None


class Playbook(BaseModel):
    opening: Tip
    use: list[Tip]
    avoid: list[Avoid]
    if_no: list[Comeback]

    def lines(self) -> list[Tip | Comeback]:
        """Everything the user is told to say, in a fixed order the checker can number."""
        return [self.opening, *self.use, *self.if_no]


class Problem(BaseModel):
    number: int
    reason: str


class Check(BaseModel):
    problems: list[Problem]
