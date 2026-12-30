"""How close a moment is to each brand, worked out on our own machine. Costs no tokens."""

import os
from functools import cache

import numpy as np

REPO, REVISION = "minishlab/potion-base-8M", "bf8b056651a2c21b8d2565580b8569da283cab23"      # MIT licence


def save(folder: str | None = None) -> str:
    """Downloads exactly this version of the model: numbers and a word list, no code. Built into the image."""
    from huggingface_hub import snapshot_download
    return snapshot_download(REPO, revision=REVISION, local_dir=folder,
                             allow_patterns=["*.json", "*.safetensors", "README.md"])


@cache
def model():
    from model2vec import StaticModel
    return StaticModel.from_pretrained(os.environ.get("EMBED_MODEL") or save())


def vectors(texts: list[str]) -> np.ndarray:
    v = model().encode(texts)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def closeness(text: str, brands: list[dict]) -> dict[str, float]:
    """For each brand, the best match between the moment and one line of the brand's profile (0 to 1)."""
    moment = vectors([text])[0]
    return {b["id"]: round(max(0.0, float((vectors(b["about"]) @ moment).max())), 2) for b in brands}
