"""Split a repository into chunks and store each one twice: its words for FTS5, its embedding for sqlite-vec."""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import sqlite_vec
from pydantic import BaseModel

CHUNK_LINES = 20  # project choice: a chunk is at most 20 lines, so a small function stays in one piece
SUFFIXES = {".py", ".html"}
SKIP_DIRS = {".git", ".venv", "__pycache__", "node_modules"}
DIMENSIONS = 384  # BAAI/bge-small-en-v1.5 returns 384 numbers per text
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "  # model card: queries only

Embed = Callable[[list[str]], list[list[float]]]


class Chunk(BaseModel):
    """A piece of one file: its id is "path:first line", the form an answer cites."""

    id: str
    text: str


def chunk_repo(repo: Path) -> list[Chunk]:
    """Every Python file and template, cut into pieces of CHUNK_LINES lines, in sorted path order."""
    chunks = []
    files = (p for p in repo.rglob("*") if p.is_file() and p.suffix in SUFFIXES)
    for path in sorted(p for p in files if not SKIP_DIRS & set(p.relative_to(repo).parts)):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for start in range(0, len(lines), CHUNK_LINES):
            text = "\n".join(lines[start : start + CHUNK_LINES])
            chunks.append(Chunk(id=f"{path.relative_to(repo).as_posix()}:{start + 1}", text=text))
    return chunks


def open_index(path: str = ":memory:") -> sqlite3.Connection:
    """A SQLite database with sqlite-vec loaded and three tables that share one rowid per chunk."""
    db = sqlite3.connect(path)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    db.execute("CREATE TABLE IF NOT EXISTS chunk(id TEXT UNIQUE, text TEXT)")
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunk_words USING fts5(text)")
    db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS chunk_vectors USING vec0(embedding float[{DIMENSIONS}])")
    return db


def add_chunks(*args: object, **kwargs: object) -> NoReturn:
    """Store each chunk's words for FTS5 and its embedding for sqlite-vec; lesson 05 replaces this stub."""
    raise NotImplementedError("Lesson 05 builds this")


def build_index(repo: Path, embed: Embed) -> sqlite3.Connection:
    """A new in-memory index of every chunk of the repository."""
    db = open_index()
    add_chunks(db, chunk_repo(repo), embed)
    return db


def get_chunks(db: sqlite3.Connection, ids: list[str]) -> list[Chunk]:
    """The chunks with these ids, in the order given."""
    found = {row[0]: row[1] for row in db.execute("SELECT id, text FROM chunk")}
    return [Chunk(id=chunk_id, text=found[chunk_id]) for chunk_id in ids]


def load_embedder(name: str) -> Embed:
    """The local embedding model, returning unit-length vectors; needs `uv sync --group models`."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(name)

    def embed(texts: list[str]) -> list[list[float]]:
        return [[float(x) for x in row] for row in model.encode(texts, normalize_embeddings=True)]

    return embed
