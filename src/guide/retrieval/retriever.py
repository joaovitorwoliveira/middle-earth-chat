from collections.abc import Callable

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from guide.sources import Source


class GuideRetriever(BaseRetriever):
    sources: tuple[Source, ...]
    search: Callable

    def _get_relevant_documents(self, query, *, run_manager):
        return [
            Document(page_content=source.text, metadata={'title': source.title, 'revision': source.revision})
            for source in self.search(query, self.sources)
        ]
