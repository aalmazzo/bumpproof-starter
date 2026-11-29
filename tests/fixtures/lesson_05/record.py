"""Record the vectors and reranker scores that test_lesson_05.py replays, from the real local models.

Run from the repo root after `uv sync --group models`: uv run --group models python tests/fixtures/lesson_05/record.py
It needs the network once, to download both models, and writes vectors.json and relevance.json next to this file.
"""

import json
from pathlib import Path

from sentence_transformers import CrossEncoder, SentenceTransformer

from bumpproof.index import QUERY_INSTRUCTION, chunk_repo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EMBED = "BAAI/bge-small-en-v1.5"
RERANK = "mixedbread-ai/mxbai-rerank-base-v1"


def main() -> None:
    chunks = chunk_repo(ROOT / "evals" / "sample_app")
    queries = [json.loads(line)["input"]["query"] for line in (ROOT / "evals" / "retrieval.jsonl").open()]
    texts = [chunk.text for chunk in chunks] + [QUERY_INSTRUCTION + query for query in queries]
    vectors = SentenceTransformer(EMBED).encode(texts, normalize_embeddings=True)
    recorded = {text: [round(float(x), 6) for x in row] for text, row in zip(texts, vectors, strict=True)}
    (HERE / "vectors.json").write_text(json.dumps(recorded, indent=0) + "\n", encoding="utf-8")
    reranker = CrossEncoder(RERANK)
    scores = {
        query: {
            chunk.text: round(float(s), 6)
            for chunk, s in zip(chunks, reranker.predict([(query, c.text) for c in chunks]), strict=True)
        }
        for query in queries
    }
    (HERE / "relevance.json").write_text(json.dumps(scores, indent=1) + "\n", encoding="utf-8")
    print(f"{len(recorded)} vectors, {len(queries)} x {len(chunks)} reranker scores")


if __name__ == "__main__":
    main()
