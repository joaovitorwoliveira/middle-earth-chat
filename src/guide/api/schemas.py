from pydantic import BaseModel, ConfigDict, Field


class ConversationTurn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(min_length=1, max_length=1200)


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    question: str = Field(min_length=1, max_length=500)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=2)
