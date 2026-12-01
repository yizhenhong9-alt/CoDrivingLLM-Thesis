"""Offline reviewed evidence, copy-only preparation and continuation regressions."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from validation import retain_m36_seed0 as retain
from validation.run_exact_memory_batch import execute_seeds
from llm_controller.local_memory import canonical


class Tests(unittest.TestCase):
    def boundary(self):
        row = dict(seed=0,status='verified',final_count=retain.COUNT,
                   final_snapshot_sha256=retain.SNAPSHOT)
        return dict(experiment='M37',seeds=list(range(1,20)),episodes=[row]), {str(i):{} for i in range(396)}

    def test_continues_one_through_nineteen_without_seed0(self):
        report,known = self.boundary()
        seen = []
        def run(seed,records,previous):
            seen.append(seed)
            self.assertEqual(len(records),395+seed)
            self.assertEqual(previous,retain.SNAPSHOT if seed == 1 else 'snapshot-'+str(seed-1))
            return dict(final_count=len(records)+1,final_snapshot_sha256='snapshot-'+str(seed),
                        steps=1,outcome='cav_collision'),{'new-'+str(seed):{}}
        execute_seeds(report,known,retain.SNAPSHOT,run,lambda:None,retained=True)
        self.assertEqual(seen,list(range(1,20)))
        self.assertEqual(len(known),415)

    def test_bad_boundary_and_failed_seed_never_advance(self):
        for kind in ('count','snapshot','scope','row'):
            report,known = self.boundary()
            previous = retain.SNAPSHOT
            if kind == 'count': known.pop('0')
            if kind == 'snapshot': previous = 'bad'
            if kind == 'scope': report['seeds'] = list(range(20))
            if kind == 'row': report['episodes'][0]['status'] = 'running'
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                execute_seeds(report,known,previous,lambda *a:self.fail(),lambda:None,retained=True)
        report,known = self.boundary()
        seen = []
        def fail(seed,*args):
            seen.append(seed)
            raise ValueError('failed seed1; partial writes retained')
        with self.assertRaisesRegex(ValueError,'failed seed1'):
            execute_seeds(report,known,retain.SNAPSHOT,fail,lambda:None,retained=True)
        self.assertEqual(seen,[1])
        self.assertEqual(len(known),396)

    def test_copy_requires_every_id_text_and_metadata(self):
        known = {str(i):dict(text='text'+str(i),metadata={'source':{'test_only':False}}) for i in range(396)}
        data = dict(ids=list(known),documents=[v['text'] for v in known.values()],
                    metadatas=[{'codriving:metadata_json':canonical(v['metadata'])} for v in known.values()])
        store = NS(count=lambda:396,snapshot_sha256=lambda:retain.SNAPSHOT,
                   collection=NS(get=lambda **kw:data))
        retain.verify_copy(store,known)
        data['documents'][0] = 'changed'
        with self.assertRaisesRegex(ValueError,'text/metadata'):retain.verify_copy(store,known)
        data['documents'][0] = known['0']['text']
        data['ids'][0] = data['ids'][1]
        with self.assertRaisesRegex(ValueError,'ID/shape'):retain.verify_copy(store,known)

    def test_preparation_opens_only_copy_preserves_source_and_rejects_reuse(self):
        def inventory(folder):
            return {p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in folder.rglob('*') if p.is_file()}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source,run = root/'source',root/'target'
            original = source/'experiment-chroma'
            original.mkdir(parents=True);run.mkdir()
            (original/'chroma.sqlite3').write_bytes(b'retained database bytes')
            (source/'batch-result.json').write_text('{}')
            ref = root/'reference.json'
            ref.write_text(json.dumps(dict(source_sha256={'batch-result.json':'checked by load_evidence'})))
            opened = []
            class Store:
                def __init__(self,path,*args,**kwargs): opened.append(path)
                def __enter__(self): return self
                def __exit__(self,*args): pass
            with patch.object(retain,'SOURCE',source),patch.object(retain,'REFERENCE',ref), \
                 patch.object(retain,'personal_path',side_effect=lambda p:p), \
                 patch.object(retain,'inventory',side_effect=inventory), \
                 patch.object(retain,'load_evidence',return_value=({},{})), \
                 patch.object(retain,'check_decision_sources',return_value={}), \
                 patch.object(retain,'offline_env',return_value={}), \
                 patch.object(retain,'verify_copy'), \
                 patch('llm_controller.chroma_memory.ChromaMemoryStore',Store):
                before = inventory(original)
                retain.prepare(source,run)
                self.assertEqual(opened,[run/'experiment-chroma'])
                self.assertEqual(inventory(original),before)
                receipt = json.loads((run/'retained-seed0.json').read_text())
                self.assertEqual(receipt['status'],'ready')
                self.assertTrue(receipt['source_unchanged'])
                with self.assertRaisesRegex(ValueError,'fresh disjoint'):retain.prepare(source,run)
                failed = root/'failed';failed.mkdir()
                with patch.object(retain,'verify_copy',side_effect=ValueError('wrong snapshot')):
                    with self.assertRaisesRegex(ValueError,'wrong snapshot'):retain.prepare(source,failed)
                self.assertEqual(json.loads((failed/'retained-seed0.json').read_text())['status'],'failed')
                self.assertTrue((failed/'experiment-chroma').is_dir())
                self.assertEqual(inventory(original),before)


if __name__ == '__main__':
    unittest.main()
