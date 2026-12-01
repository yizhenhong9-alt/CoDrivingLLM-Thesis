"""M30 explicit bounded gate, rolling writes and default terminal gate regression."""
import copy
import unittest
from unittest.mock import patch
from validation.check_memory_episode import terminal_sample
from validation.accept_memory_episode import validate_episode
from validation.accept_exact_traffic import validate_run


class Tests(unittest.TestCase):
    def sample(self):
        outer, episode, steps = terminal_sample()
        outer['status'] = 'project_step_limit_reached'
        episode['status'] = 'step_limit_reached'
        steps[0]['done'] = False
        return outer,episode,steps

    def test_bounded_scope_is_opt_in(self):
        rows = self.sample()
        with self.assertRaises(ValueError):
            validate_episode(*rows)
        validate_episode(*rows,bounded_steps=1)

    def test_bounded_terminal_and_invalid_limits(self):
        validate_episode(*terminal_sample(),bounded_steps=20)
        for value in (0,True,301,-1):
            with self.subTest(value=value),self.assertRaises(ValueError):
                validate_episode(*terminal_sample(),bounded_steps=value)

    def test_partial_failure_not_treated_as_limit(self):
        outer,ep,steps = self.sample()
        for kind in ('short','failure','done','writes'):
            a,b,c=copy.deepcopy((outer,ep,steps))
            bound=1
            if kind == 'short': bound=20
            if kind == 'failure': a['traffic_exit_code']=1
            if kind == 'done': c[0]['done']=True
            if kind == 'writes': b['memory_session']['writes']-=1
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                validate_episode(a,b,c,bounded_steps=bound)

    def test_online_gate_retains_full_rolling_validator_and_label_guard(self):
        outer,ep,steps=terminal_sample()
        ep.update(seed=1,settings=dict(max_steps=20,wall_seconds=1800))
        session=ep['memory_session']
        service=dict(writable=True,count=session['final_count'],snapshot_sha256=session['final_snapshot_sha256'])
        with patch('validation.accept_exact_traffic.SNAPSHOT',session['initial_snapshot_sha256']), \
             patch('validation.accept_exact_traffic.COUNT',0), \
             patch('validation.accept_exact_traffic.validate_labels') as labels:
            receipt=validate_run(outer,ep,steps,{},service)
            self.assertEqual(receipt['writes'],4)
            labels.assert_called_once_with(steps[0])
            bad=dict(service,count=999)
            with self.assertRaisesRegex(ValueError,'corpus'):
                validate_run(outer,ep,steps,{},bad)


if __name__ == '__main__':
    unittest.main()
