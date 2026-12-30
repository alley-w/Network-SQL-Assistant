"""Local Model2Vec embeddings. No question or schema leaves the process here."""
from functools import lru_cache
import re

from network_sql.assets import DATA


def installed():
    return all((DATA / "embeddings" / name).is_file()
               for name in ("config.json", "tokenizer.json", "model.safetensors"))


@lru_cache(maxsize=1)
def model():
    if not installed():
        raise ValueError("Install the local model with python -m network_sql.assets embeddings.")
    from model2vec import StaticModel
    return StaticModel.from_pretrained(str((DATA / "embeddings").resolve()))


def words(identifier):
    return re.sub(r"([a-z])([A-Z])", r"\1 \2", identifier).replace("_", " ")


@lru_cache(maxsize=16)
def document_vectors(documents):
    return model().encode(list(documents), normalize=True)


def similarities(catalog, question):
    documents = tuple(" ".join([words(t)] * 3 + [words(c) for c, *_ in info.columns])
                      for t, info in catalog.items())
    vector = model().encode(question, normalize=True)
    scores = document_vectors(documents) @ vector
    return dict(zip(catalog, scores.tolist()))
