"""RAG: index the bank policies, then search them.

uv run rag.py                 update the index
uv run rag.py "a question"    update it, then test a search
"""
import hashlib
import sys
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_ollama import OllamaEmbeddings

FOLDER = Path(__file__).parent
POLICIES = FOLDER / "policies"


# EMBEDDINGS: text -> vector. This model expects a label in front of the text.
class PolicyEmbeddings(OllamaEmbeddings):
    def embed_documents(self, texts):
        return super().embed_documents([f"search_document: {t}" for t in texts])

    def embed_query(self, text):
        # call the parent's method directly, so only one label is added
        return super().embed_documents([f"search_query: {text}"])[0]


# VECTOR DATABASE: a small server, so the agent and the indexer share one live index
# Start it with: uv run chroma run --path policy_index --port 8001
def open_store(embeddings=None, port=8001) -> Chroma:
    return Chroma(
        collection_name="policies",
        embedding_function=embeddings or PolicyEmbeddings(model="nomic-embed-text"),
        host="localhost",
        port=port,
        collection_metadata={"hnsw:space": "cosine"},
    )


# CHUNKING: one chunk per "##" section, with the document title kept on top
def split(doc_id: str, text: str) -> list[Document]:
    digest = hashlib.sha256(text.encode()).hexdigest()
    title, *sections = text.split("\n## ")
    title = title.strip().lstrip("# ")
    return [
        Document(
            page_content=f"{title}\n{section.strip()}",
            metadata={"doc_id": doc_id, "hash": digest,
                      "source": f"{title}, {section.splitlines()[0]}"},
        )
        for section in sections
    ]


# INCREMENTAL INDEXING: only new or changed documents are embedded
def index_document(store: Chroma, doc_id: str, text: str) -> str:
    old = store.get(where={"doc_id": doc_id})
    chunks = split(doc_id, text)
    if not chunks:
        raise ValueError(f"{doc_id} has no '## ' sections")
    if {m["hash"] for m in old["metadatas"]} == {chunks[0].metadata["hash"]}:
        return "unchanged"

    ids = [f"{doc_id}:{i}" for i in range(len(chunks))]
    store.add_documents(chunks, ids=ids)          # adds or replaces
    stale = [i for i in old["ids"] if i not in ids]
    if stale:
        store.delete(ids=stale)                   # the document got shorter
    return "updated" if old["ids"] else "added"


def delete_document(store: Chroma, doc_id: str):
    ids = store.get(where={"doc_id": doc_id})["ids"]
    if ids:
        store.delete(ids=ids)


def sync(store: Chroma, folder: Path = POLICIES) -> dict[str, str]:
    """Make the index match the folder."""
    files = {p.stem: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md"))}
    result = {doc_id: index_document(store, doc_id, text) for doc_id, text in files.items()}
    for doc_id in {m["doc_id"] for m in store.get()["metadatas"]} - set(files):
        delete_document(store, doc_id)
        result[doc_id] = "deleted"
    return result


def search(store: Chroma, question: str, k: int = 5):
    """Return the k closest chunks. A lower distance means a closer match."""
    return store.similarity_search_with_score(question, k=k)


if __name__ == "__main__":
    store = open_store()
    for doc_id, status in sync(store).items():
        print(f"{status:10} {doc_id}")
    if len(sys.argv) > 1:
        for doc, distance in search(store, sys.argv[1]):
            print(f"\n[{distance:.3f}] {doc.metadata['source']}\n{doc.page_content}")
