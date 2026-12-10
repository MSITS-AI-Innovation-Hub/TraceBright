"""Text embeddings from Nova 2 on Bedrock, and the maths to compare them."""
import json
import math
from typing import Callable, Literal

from core.settings import REGION

EMBEDDING_MODEL = "amazon.nova-2-multimodal-embeddings-v1:0"
DIMENSIONS = 1024

Kind = Literal["document", "query"]
# embed(text, kind) -> vector. The kind picks Nova's embedding purpose.
Embedder = Callable[[str, Kind], list[float]]

_PURPOSE = {"document": "GENERIC_INDEX", "query": "TEXT_RETRIEVAL"}


def request_body(text: str, kind: Kind) -> dict:
    return {
        "schemaVersion": "nova-multimodal-embed-v1",
        "taskType": "SINGLE_EMBEDDING",
        "singleEmbeddingParams": {
            "embeddingPurpose": _PURPOSE[kind],
            "embeddingDimension": DIMENSIONS,
            "text": {"truncationMode": "END", "value": text},
        },
    }


def nova_embedder(client=None) -> Embedder:
    def embed(text: str, kind: Kind = "document") -> list[float]:
        nonlocal client
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("bedrock-runtime", region_name=REGION,
                                  config=Config(connect_timeout=5, read_timeout=20, retries={"max_attempts": 2}))
        response = client.invoke_model(
            modelId=EMBEDDING_MODEL, body=json.dumps(request_body(text, kind)),
            accept="application/json", contentType="application/json",
        )
        return json.loads(response["body"].read())["embeddings"][0]["embedding"]
    return embed


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
