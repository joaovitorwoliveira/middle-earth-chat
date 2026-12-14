from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True)
class Source:
    title: str
    revision: int
    text: str

    @property
    def url(self):
        return f"https://tolkiengateway.net/w/index.php?title={quote(self.title.replace(' ', '_'), safe='')}&oldid={self.revision}"
