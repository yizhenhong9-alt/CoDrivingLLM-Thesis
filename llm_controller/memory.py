"""Author memory interface backed by private Chroma and loopback MiniLM."""
from math import fsum
from uuid import uuid4

import chromadb
from chromadb.config import Settings
from chromadb.telemetry.product import ProductTelemetryClient, ProductTelemetryEvent
from overrides import override

from .local_embedding import LocalEmbedding, MODEL, canonical, manifest


class DisabledTelemetry(ProductTelemetryClient):
    @override
    def capture(self, event: ProductTelemetryEvent) -> None:
        pass


class DrivingMemory:
    embedding_model = MODEL

    def __init__(self, env, directory, *, embedding_port, embedding_schema):
        service_manifest = manifest(embedding_schema)
        self.embedding = LocalEmbedding(service_manifest, port=embedding_port)
        self.embedding_manifest = service_manifest
        self.audit_record = None
        identity = {
            "scene": env.spec.id,
            "embedding_manifest": canonical(service_manifest),
            "memory_schema": "author-last-two-query-last-one-write-v1",
            "hnsw:space": "cosine",
        }
        client = chromadb.PersistentClient(
            path=str(directory),
            settings=Settings(
                anonymized_telemetry=False,
                chroma_product_telemetry_impl=f"{__name__}.DisabledTelemetry",
            ),
        )
        name = "baseline_minilm"
        names = {collection.name for collection in client.list_collections()}
        if names - {name}:
            raise ValueError("Use a dedicated Baseline MiniLM memory directory")
        if name in names:
            self.collection = client.get_collection(name, embedding_function=None)
            if self.collection.metadata != identity:
                raise ValueError("Memory directory scene, model or schema mismatch")
        else:
            self.collection = client.create_collection(
                name, metadata=identity, embedding_function=None)

    def retrieveMemory(self, query_scenario, top_k=5):
        count = self.collection.count()
        if not count:
            if self.audit_record:
                self.audit_record("memory_retrieval", query=query_scenario, count=0,
                                  hnsw=[], exact=[])
            return []
        query = self.embedding.encode([query_scenario])[0]
        results = self.collection.query(
            query_embeddings=[query],
            n_results=min(top_k, count),
            include=["metadatas", "distances"],
        )
        if self.audit_record:
            rows = self.collection.get(include=["embeddings", "documents"])
            # The MiniLM service validates L2-normalized vectors.
            scored = [(key, fsum(a * b for a, b in zip(query, embedding)), document)
                      for key, embedding, document in
                      zip(rows["ids"], rows["embeddings"], rows["documents"])]
            exact = sorted(scored, key=lambda row: (-row[1], row[0]))[:top_k]
            self.audit_record("memory_retrieval", query=query_scenario, count=count,
                              hnsw=list(zip(results["ids"][0], results["distances"][0])),
                              exact=exact)
        return results["metadatas"][0]

    def addMemory(self, sce_descrip, human_question, negotiation, action, comments):
        self.collection.add(
            ids=[uuid4().hex],
            documents=[sce_descrip],
            embeddings=self.embedding.encode([sce_descrip]),
            metadatas=[{
                "human_question": human_question,
                "negotiation_result": negotiation,
                "final_action": action,
                "comments": comments,
            }],
        )
