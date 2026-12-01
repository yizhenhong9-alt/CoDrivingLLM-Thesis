"""Exact cosine over Chroma's stored rows. No encoder, index or cache."""
import json
import math

from .local_memory import texts_checked, vector


def rank_chroma_rows(data, embedding, dimension):
    query = vector(embedding, dimension)
    columns = [data.get(key) for key in ('ids', 'documents', 'metadatas', 'embeddings')]
    if any(column is None for column in columns):
        raise ValueError('Missing exact-search column')
    if len({len(column) for column in columns}) != 1:
        raise ValueError('Invalid exact-search shape')
    norm = math.hypot(*query)
    rows, seen = [], set()
    for key, text, metadata, stored in zip(*columns):
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError('Invalid/duplicate exact-search ID')
        seen.add(key)
        texts_checked([text])
        if hasattr(stored, 'tolist'):
            stored = stored.tolist()
        saved = vector(stored, dimension)
        decoded = json.loads(metadata['codriving:metadata_json'])
        if not isinstance(decoded, dict) or not isinstance(decoded.get('source'), dict) or not decoded['source']:
            raise ValueError('Missing source metadata')
        score = math.fsum(a*b for a, b in zip(query, saved))/(norm*math.hypot(*saved))
        score = max(-1., min(1., score))
        rows.append(dict(id=key, text=text, metadata=decoded, score=score, distance=1-score))
    return sorted(rows, key=lambda row: (-row['score'], row['id']))
