"""Client for the Thesis Spark CPU MiniLM service."""
import hashlib
import json
import math
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
REVISION = '717413c64de70e37b55cf53c9cdff0e2d331fac3'


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':'))


def manifest(query_schema, scene='intersection-multi-agent-v0'):
    if not isinstance(query_schema, str) or not query_schema.strip():
        raise ValueError('Explicit query schema required')
    return dict(format_version=1, model=MODEL, revision=REVISION, dimension=384,
                pooling='attention-mask-mean', normalization='l2',
                max_tokens=256, truncation='reject', query_schema=query_schema,
                scene=scene, metric='cosine')


def validate_manifest(value):
    if not isinstance(value, dict) or value != manifest(value.get('query_schema'), value.get('scene')):
        raise ValueError('Unsupported memory manifest')
    if value['scene'] != 'intersection-multi-agent-v0':
        raise ValueError('Unsupported memory scene')
    return json.loads(canonical(value))


def vector(value, dimension):
    if not isinstance(value, list) or len(value) != dimension:
        raise ValueError('Embedding dimension mismatch')
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in value):
        raise ValueError('Non-finite/non-numeric embedding')
    norm = math.hypot(*value)
    if not math.isfinite(norm) or norm == 0 or abs(norm-1) > 1e-4:
        raise ValueError('Expected a finite L2-normalized nonzero embedding')
    return [float(x) for x in value]


def texts_checked(texts):
    if (not isinstance(texts, list) or not 1 <= len(texts) <= 32 or
            any(not isinstance(t, str) or not t.strip() or len(t) > 16384 for t in texts)):
        raise ValueError('Expected 1..32 nonempty texts, at most 16384 characters each')
    return texts


def text_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        raise ValueError('Embedding redirects forbidden')


class LocalEmbedding:
    def __init__(self, expected_manifest, port=18081, timeout=30):
        self.manifest = validate_manifest(expected_manifest)
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError('Invalid embedding port')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('Invalid embedding timeout')
        self.url = 'http://127.0.0.1:{}/embed'.format(port)
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def encode(self, texts):
        texts_checked(texts)
        body = canonical(dict(manifest=self.manifest, texts=texts)).encode('utf-8')
        request = Request(self.url, data=body, headers={'Content-Type': 'application/json'})
        with self.opener.open(request, timeout=self.timeout) as response:
            raw = response.read(8*1024*1024+1)
        if len(raw) > 8*1024*1024:
            raise ValueError('Embedding response too large')
        result = json.loads(raw.decode('utf-8'))
        if result.get('manifest') != self.manifest:
            raise ValueError('Embedding service manifest mismatch')
        rows = result.get('data')
        if not isinstance(rows, list) or len(rows) != len(texts):
            raise ValueError('Embedding response count mismatch')
        vectors = []
        for index, (row, text) in enumerate(zip(rows, texts)):
            if (type(row.get('index')) is not int or row['index'] != index or
                    row.get('text_sha256') != text_hash(text)):
                raise ValueError('Embedding response input order mismatch')
            vectors.append(vector(row.get('embedding'), self.manifest['dimension']))
        return vectors
