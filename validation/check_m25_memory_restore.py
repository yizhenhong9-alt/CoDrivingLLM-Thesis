"""Direction1 scope/boundary regressions. No real Chroma/model/service imports at runtime."""
import ast
from contextlib import contextmanager, nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from llm_controller import local_memory as lm
from validation import recover_m25_seed18 as recovery
from validation.collect_memory_batch import selected_files


def sample():
    retained={'keep-{}'.format(i):dict(text='retained '+str(i),metadata={
        'source':{'test_only':i<396},'final_action':'[1]'}) for i in range(8064)}
    excluded={'exclude-{}'.format(i):dict(text='partial '+str(i),metadata={
        'source':{'test_only':False},'final_action':'[3]'}) for i in range(664)}
    rows=deepcopy({**retained,**excluded}); deleted=[]
    def get(**unused):
        return dict(ids=list(rows),documents=[v['text'] for v in rows.values()],
            metadatas=[{'codriving:metadata_json':lm.canonical(v['metadata'])} for v in rows.values()])
    def delete(*,ids):
        deleted.extend(ids)
        for key in ids: del rows[key]
    store=NS(writable=True,count=lambda:len(rows),snapshot_sha256=lambda:
        recovery.BEFORE if set(rows)==set(retained)|set(excluded) else recovery.AFTER if set(rows)==set(retained) else 'bad',
        collection=NS(get=get,delete=delete))
    return retained,excluded,rows,deleted,store


class Tests(unittest.TestCase):
    def test_only_the_664_reviewed_ids_removed(self):
        kept,bad,rows,deleted,store=sample()
        before=deepcopy(kept)
        recovery.restore_copy(store,kept,bad)
        self.assertEqual(set(deleted),set(bad)); self.assertEqual(len(deleted),664)
        self.assertEqual(rows,before)
        self.assertEqual(store.count(),8064)

    def test_bad_boundary_payload_and_unknown_ids_block_before_delete(self):
        for kind in ('snapshot','count','id','text','metadata','readonly','overlap','shape'):
            with self.subTest(kind=kind):
                kept,bad,rows,deleted,store=sample()
                if kind=='snapshot': store.snapshot_sha256=lambda:'wrong'
                if kind=='count': store.count=lambda:8727
                if kind=='id': rows['unknown']=rows.pop('exclude-0')
                if kind=='text': rows['keep-0']['text']='changed'
                if kind=='metadata': rows['keep-0']['metadata']['source']['test_only']=False
                if kind=='readonly': store.writable=False
                if kind=='overlap': bad['keep-0']=kept['keep-0']
                if kind=='shape':
                    original=store.collection.get
                    store.collection.get=lambda **kw:dict(original(**kw),documents=[])
                with self.assertRaises(ValueError): recovery.restore_copy(store,kept,bad)
                self.assertEqual(deleted,[])

    def test_failed_post_delete_verification_is_not_success(self):
        kept,bad,rows,deleted,store=sample()
        store.collection.delete=lambda **kw:None
        with self.assertRaises(ValueError): recovery.restore_copy(store,kept,bad)
        self.assertEqual(len(rows),8728)

    def test_changed_evidence_rejected_without_opening_store(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); ref=root/'ref.json'; (root/'evidence.json').write_text('changed')
            ref.write_text(json.dumps({'source_files_sha256':{'evidence.json':'wrong'}}))
            with patch.object(recovery,'CONTRACT',ref),patch.object(recovery,'check_decision_sources') as audit:
                with self.assertRaisesRegex(ValueError,'evidence mismatch'): recovery.load_evidence(root)
                audit.assert_not_called()

    def test_prepare_opens_only_the_copy_and_preserves_original_bytes(self):
        kept,bad,rows,deleted,store=sample()
        with tempfile.TemporaryDirectory() as temp,patch.object(lm,'OWNER',Path(temp)),patch.dict(os.environ):
            root=Path(temp); source=root/'original'; source.mkdir(); run=root/'copy'; run.mkdir()
            db=source/'experiment-chroma'; db.mkdir(); (db/'chroma.sqlite3').write_bytes(b'original860')
            (source/'batch-result.json').write_text('{}')
            before=recovery.inventory(db)
            with patch.object(sys,'platform','linux'),patch.object(recovery.platform,'machine',return_value='aarch64'), \
                 patch.object(sys,'prefix','/home/nclab/Yizhen/envs/memory-chroma0415-py312'), \
                 patch.object(sys,'argv',['prepare','--source',str(source),'--run-dir',str(run)]), \
                 patch.object(recovery,'load_evidence',return_value=({'git_commit':'old'},kept,bad)), \
                 patch.object(recovery,'check_decision_sources',return_value={}), \
                 patch('llm_controller.chroma_memory.ChromaMemoryStore',return_value=nullcontext(store)) as factory:
                recovery.main()
            self.assertEqual(factory.call_args.args[0],run/'experiment-chroma')
            self.assertEqual(recovery.inventory(db),before)
            result=json.loads((run/'seed18-recovery.json').read_text())
            self.assertEqual(result['status'],'ready'); self.assertEqual(result['restored_count'],8064)
            self.assertTrue(result['source_unchanged'] and result['physical_copy_verified'])
            self.assertEqual((db/'chroma.sqlite3').read_bytes(),b'original860')

    def test_active_or_stale_source_lock_is_never_removed(self):
        kept,bad,unused,deleted,store=sample()
        with tempfile.TemporaryDirectory() as temp,patch.object(lm,'OWNER',Path(temp)):
            root=Path(temp); source=root/'source'; source.mkdir(); run=root/'run'; run.mkdir()
            (source/'experiment-chroma').mkdir(); lock=source/'experiment-chroma/writer.lock'; lock.write_text('other writer')
            with patch.object(sys,'platform','linux'),patch.object(recovery.platform,'machine',return_value='aarch64'), \
                 patch.object(sys,'prefix','/home/nclab/Yizhen/envs/memory-chroma0415-py312'), \
                 patch.object(sys,'argv',['prepare','--source',str(source),'--run-dir',str(run)]), \
                 patch.object(recovery,'load_evidence',return_value=({'git_commit':'old'},kept,bad)), \
                 patch.object(recovery,'check_decision_sources',return_value={}):
                with self.assertRaisesRegex(ValueError,'writer lock'): recovery.main()
            self.assertEqual(lock.read_text(),'other writer')
            self.assertFalse((run/'experiment-chroma').exists())


if __name__=='__main__':
    unittest.main(verbosity=2)
