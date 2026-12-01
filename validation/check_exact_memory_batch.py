"""M31 sequence, failure stop, provenance and result-classification regressions."""
import tempfile
from pathlib import Path
import unittest
from validation.run_exact_memory_batch import execute_seeds, outcome, WALL_SECONDS, MAX_STEPS
from validation.collect_memory_batch import selected_files


class Tests(unittest.TestCase):
    def test_fresh_sequence_zero_through_nineteen(self):
        report,known,seen = dict(episodes=[]),{},[]
        def run(seed,records,previous):
            self.assertEqual(seed,len(records))
            self.assertEqual(previous,'snapshot-'+str(seed))
            seen.append(seed)
            return dict(final_count=seed+1,final_snapshot_sha256='snapshot-'+str(seed+1),
                        steps=1,outcome='all_arrived_inferred'),{str(seed):{'seed':seed}}
        final=execute_seeds(report,known,'snapshot-0',run,lambda:None)
        self.assertEqual(seen,list(range(20)))
        self.assertEqual(final,'snapshot-20')
        self.assertEqual(len(known),20)
        self.assertTrue(all(r['status']=='verified' for r in report['episodes']))

    def test_failure_no_retry_no_later_seed(self):
        report,known,seen=dict(episodes=[]),{},[]
        def run(seed,records,previous):
            seen.append(seed)
            if seed == 2:
                raise ValueError('parser rejected; partial writes retained by caller')
            return dict(final_count=seed+1,final_snapshot_sha256=str(seed),steps=1,outcome='cav_collision'),{str(seed):{}}
        with self.assertRaisesRegex(ValueError,'parser rejected'):
            execute_seeds(report,known,'empty',run,lambda:None)
        self.assertEqual(seen,[0,1,2])
        self.assertEqual(len(known),2)
        self.assertEqual(report['episodes'][-1]['status'],'running')

    def test_reject_retained_pilot_or_existing_rows(self):
        for rows,known in [([],{'old':{}}),([{'seed':0}],{})]:
            with self.assertRaisesRegex(ValueError,'empty sequence'):
                execute_seeds(dict(episodes=rows),known,'x',lambda *a:self.fail(),lambda:None)

    def test_duplicate_record_and_count_mismatch_rejected(self):
        for bad in ('duplicate','count'):
            def run(seed,records,previous):
                key='0' if bad=='duplicate' else str(seed)
                return dict(final_count=999 if bad=='count' else seed+1,
                    final_snapshot_sha256='s',steps=1,outcome='cav_collision'),{key:{}}
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                execute_seeds(dict(episodes=[]),{},'empty',run,lambda:None)

    def test_collision_and_environment_timeout_are_valid_distinct_outcomes(self):
        ep=dict(config=dict(duration=50,policy_frequency=5))
        step=dict(info=dict(cav_crashed=False,agents_dones=[True]*4),final_vehicles=[dict(crashed=False)])
        self.assertEqual(outcome(ep,[step]),'all_arrived_inferred')
        self.assertEqual(outcome(ep,[step]*249),'environment_time_limit')
        step['info']['cav_crashed']=True
        self.assertEqual(outcome(ep,[step]*249),'cav_collision')
        self.assertEqual((MAX_STEPS,WALL_SECONDS),(300,7200))

    def test_review_includes_exact_mode_and_partial_step_excludes_database_and_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            names=['service/search-mode.json','batch-result.json',
                'seed-00/live/session/traffic/episode/step-0010.json',
                'seed-00/live/session/server-console.txt',
                'experiment-chroma/chroma.sqlite3','service/hf_home/config.json']
            for name in names:
                path=root/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text('test')
            selected={p.relative_to(root).as_posix() for p in selected_files(root)}
            self.assertEqual(selected,set(names[:4]))


if __name__ == '__main__':
    unittest.main()
