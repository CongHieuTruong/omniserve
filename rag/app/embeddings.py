from collections.abc import Sequence

from fastembed import TextEmbedding
from starlette.concurrency import run_in_threadpool


class Embedder:
    def __init__(self, model_name: str) -> None:
        self._model = TextEmbedding(model_name=model_name)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return await run_in_threadpool(self._embed, texts)

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [
            [float(value) for value in vector]
            for vector in self._model.embed(list(texts))
        ]
