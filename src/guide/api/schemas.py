from pydantic import BaseModel, ConfigDict, Field


HISTORY_MAX_TURNS = 2
HISTORY_MAX_ANSWER_CHARS = 1200


class ConversationTurn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=HISTORY_MAX_ANSWER_CHARS)


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    question: str = Field(min_length=1, max_length=500)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=HISTORY_MAX_TURNS)
    history_truncated: bool = False
