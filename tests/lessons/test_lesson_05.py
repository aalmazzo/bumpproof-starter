"""Lesson 05 acceptance test: chunk and index a repository, search it two ways, fuse, rerank, cite and score recall.

It runs offline and downloads no model. tests/fixtures/lesson_05/vectors.json holds the vectors that
BAAI/bge-small-en-v1.5 returned for every chunk of evals/sample_app and every query in evals/retrieval.jsonl, and
relevance.json the scores mixedbread-ai/mxbai-rerank-base-v1 gave each (query, chunk) pair; record.py in that folder
wrote both from the real models (sentence-transformers 6.3.0). answer.json is hand-made in the shape of a Messages
API response (anthropic SDK 2.12.0 types), not recorded.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import httpx2
import pytest
from conftest import FakeApi

from bumpproof import evals, index, llm, search
from bumpproof.config import Prices

pytestmark = pytest.mark.lesson(5, builds=["index", "search"])

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lesson_05"
SAMPLE_APP = ROOT / "evals" / "sample_app"
CASES = [json.loads(line) for line in (ROOT / "evals" / "retrieval.jsonl").read_text(encoding="utf-8").splitlines()]
VECTORS: dict[str, list[float]] = json.loads((FIXTURES / "vectors.json").read_text(encoding="utf-8"))
SCORES: dict[str, dict[str, float]] = json.loads((FIXTURES / "relevance.json").read_text(encoding="utf-8"))
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
STR_FORMAT = next(case for case in CASES if case["id"] == "CVE-2024-56326")["input"]["query"]


def embed(texts: list[str]) -> list[list[float]]:
    missing = [text[:60] for text in texts if text not in VECTORS]
    assert not missing, f"no recorded vector for {missing}; a chunk or a query changed, rerun record.py"
    return [VECTORS[text] for text in texts]


def relevance(query: str, texts: list[str]) -> list[float]:
    return [SCORES[query][text] for text in texts]


def indexed() -> sqlite3.Connection:
    return index.build_index(SAMPLE_APP, embed)


def test_add_chunks_stores_each_chunk_as_words_and_as_a_vector_under_one_rowid(tmp_path: Path) -> None:
    (tmp_path / "f.py").write_text("\n".join(f"line {n}" for n in range(1, 46)), encoding="utf-8")
    (tmp_path / "notes.txt").write_text("not code", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "g.py").write_text("skipped", encoding="utf-8")
    pieces = index.chunk_repo(tmp_path)
    assert [c.id for c in pieces] == ["f.py:1", "f.py:21", "f.py:41"], "20-line chunks; .txt and .venv/ left out"
    assert pieces[-1].text.count("\n") == 4, "the last chunk holds the 5 remaining lines"
    db = indexed()
    queries = ("SELECT count(*) FROM chunk", "SELECT count(*) FROM chunk_words", "SELECT count(*) FROM chunk_vectors")
    counts = [db.execute(sql).fetchone()[0] for sql in queries]
    assert counts == [12, 12, 12], f"chunk, chunk_words and chunk_vectors must each hold the 12 chunks, got {counts}"
    themes = next(c for c in index.chunk_repo(SAMPLE_APP) if c.id == "src/app/themes.py:1")
    blob = index.sqlite_vec.serialize_float32(VECTORS[themes.text])
    nearest = db.execute("SELECT rowid FROM chunk_vectors WHERE embedding MATCH ? AND k = 1", (blob,)).fetchone()[0]
    row = db.execute("SELECT id FROM chunk WHERE rowid = ?", (nearest,)).fetchone()[0]
    assert row == themes.id, "a chunk's vector must sit under the same rowid as its text; check the INSERTs"


def test_chunk_repo_skips_never_send_files_and_drops_chunks_that_hold_a_secret(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (tmp_path / "id_rsa.py").write_text("print('named like a key file')\n", encoding="utf-8")
    planted = {
        "aws.py": 'KEY = "AKIAABCDEFGHIJKLMNOP"\n',
        "pem.py": 'PEM = "-----BEGIN RSA PRIVATE KEY-----"\n',
        "sk.py": 'TOKEN = "sk-abcdefghijklmnopqrstuvwxyz0123"\n',
        "pw.py": 'password = "hunter2"\n',
        "asia.py": 'KEY = "ASIAABCDEFGHIJKLMNOP"\n',
        "end.py": 'PEM = "-----END RSA PRIVATE KEY-----"\n',
        "django.py": 'SECRET_KEY = "x1y2z3"\n',
        "ghp.py": 'T = "ghp_' + "a1B2c3D4e5" * 4 + '"\n',
        "pat.py": 'T = "github_pat_' + "a1B2c3D4e5" * 3 + '"\n',
        "stripe.py": 'T = "sk_live_' + "a1B2c3D4e5" + '"\n',
        "restricted.py": 'T = "rk_live_' + "a1B2c3D4e5" + '"\n',
        "google.py": 'T = "AIza' + "a1B2c3D4e5" * 3 + 'a1B2c"\n',
        "slack.py": 'T = "xoxb-1234567890-abcdef"\n',
        "assign.py": 'db_token: "abcd1234efgh"\n',
        "typed_pw.py": 'password: str = "hunter2"\n',
        "typed_key.py": 'api_key: str = "abcd1234efgh"\n',
        "typed_django.py": 'SECRET_KEY: str = "x1y2z3"\n',
        "assign2.py": "api_key = 'abcd1234efgh'\n",
    }
    for name, text in planted.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert [c.id for c in index.chunk_repo(tmp_path)] == ["ok.py:1"], (
        "no planted secret and no key-named file is chunked"
    )


def test_keyword_search_quotes_each_word_so_punctuation_cannot_break_the_query() -> None:
    found = search.keyword(indexed(), "the `str.format` call and the |attr filter", 3)
    assert found[:2] == ["templates/badge.html:1", "src/app/emails.py:1"], (
        f"bm25 must rank the chunks with 'attr' and 'format' first, got {found}"
    )
    assert search.keyword(indexed(), "Jinja", 3) == [], "FTS5 matches whole tokens: 'Jinja' is not 'jinja2'"


def test_vector_search_adds_the_query_instruction_and_finds_meaning() -> None:
    sent: list[str] = []

    def spy(texts: list[str]) -> list[list[float]]:
        sent.extend(texts)
        return embed(texts)

    db = indexed()
    found = search.vector(db, spy, STR_FORMAT, 3)
    assert sent == [index.QUERY_INSTRUCTION + STR_FORMAT], "the query must be embedded once, after QUERY_INSTRUCTION"
    assert found[0] == "src/app/themes.py:1", f"the sandbox advisory's nearest chunk is themes.py, got {found}"
    assert search.keyword(db, STR_FORMAT, 1) == ["src/app/admin.py:1"], "keyword search alone ranks admin.py first"


def test_rrf_adds_one_over_k_plus_rank_from_each_list() -> None:
    assert search.RRF_K == 60, "the constant is 60, as in Azure AI Search and Elasticsearch"
    assert search.rrf([["a", "b"], ["b", "c"]]) == ["b", "a", "c"], "an id in both lists must rank above ids in one"
    assert search.rrf([["a", "b"], ["c", "a"]], k=0) == ["a", "c", "b"], (
        "with k=0, a scores 1/1 + 1/2 and c 1/1; check the rank starts at 1"
    )
    # y is at rank 63 in both lists: at k=60 it scores 2/123 and x 1/61, so x wins; at k=1000 y wins
    first = ["x", *(f"a{n}" for n in range(61)), "y"]
    second = [*(f"b{n}" for n in range(62)), "y"]
    fused = search.rrf([first, second], k=60)
    assert fused.index("x") < fused.index("y"), "at k=60 x (1/61) must beat y (2/123); check the default k"
    assert fused == search.rrf([first, second]), "rrf's default k must be RRF_K"


def test_rerank_keeps_the_top_chunks_by_the_cross_encoder_score() -> None:
    chunks = [index.Chunk(id=f"f.py:{n}", text=t) for n, t in ((1, "low"), (21, "high"), (41, "middle"))]
    scores = {"low": 0.1, "high": 0.9, "middle": 0.5}
    top = search.rerank(lambda query, texts: [scores[t] for t in texts], "q", chunks, 2)
    assert [c.id for c in top] == ["f.py:21", "f.py:41"], "rerank must sort by score, highest first, and keep top"


def test_recall_at_k_is_the_share_of_relevant_chunks_returned() -> None:
    case = evals.Case(id="c", input={}, expected={"relevant": ["a.py:1", "b.html:1"]})
    assert search.score_recall(case, ["a.py:1", "x.py:1", "y.py:1"]) == 0.5, "one of two relevant chunks is 0.5"
    assert search.score_recall(case, ["b.html:1", "a.py:1"]) == 1.0


def test_the_retrieval_eval_scores_the_hybrid_and_the_reranked_ranking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    fused, reranked = search.retrieval_eval(embed, relevance, 3, 0.80)
    assert len(fused.scores) == 5 and all(len(s) == 1 for s in fused.scores.values()), "5 cases, 1 trial each"
    assert fused.mean() == pytest.approx(0.9), f"recorded hybrid recall@3 is 0.9, got {fused.summary()}"
    assert fused.passed(), "hybrid recall@3 of 0.9 reaches the 0.80 threshold"
    assert reranked.mean() == pytest.approx(0.5), f"recorded reranked recall@3 is 0.5, got {reranked.summary()}"


def test_answer_sends_the_sources_and_the_advisory_and_checks_citations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)
    fake = FakeApi((FIXTURES / "answer.json").read_text(encoding="utf-8"))
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    chunks = [c for c in index.chunk_repo(SAMPLE_APP) if c.id == "src/app/themes.py:1"]
    message = search.answer(client, "claude-haiku-5-5", HAIKU, STR_FORMAT, chunks)
    body = fake.sent(0)
    assert body["thinking"] == {"type": "disabled"}, "thinking would spend the max_tokens the answer needs"
    assert body["system"] == search.ANSWER, "the citation instruction goes in the system prompt"
    content = body["messages"][0]["content"]
    assert f'<source id="src/app/themes.py:1">\n{chunks[0].text}\n</source>' in content, "each chunk is a <source>"
    assert f"<advisory>\n{STR_FORMAT}\n</advisory>" in content, "the advisory follows the sources"
    text = "".join(block.text for block in message.content if block.type == "text")
    assert search.bad_citations(text, chunks) == [], "every id in the recorded answer was given to the model"


def test_bad_citations_names_ids_the_model_was_never_given() -> None:
    chunks = [index.Chunk(id="src/app/themes.py:1", text="x")]
    text = "Uploads are rendered [src/app/themes.py:1] and filtered [src/app/admin.py:40]."
    assert search.bad_citations(text, chunks) == ["src/app/admin.py:40"], "admin.py:40 was not a source"
