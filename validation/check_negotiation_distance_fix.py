"""M32 stdlib regressions, actual helper AST, no simulator/model imports."""
import ast
import copy
import json
import math
from pathlib import Path
import re
from types import SimpleNamespace as NS
import unittest

from llm_controller.qwen_step import strict_negotiation_instruction
from llm_controller.output_schema import parse_negotiation, OutputValidationError

ROOT = Path(__file__).resolve().parents[1]


def helpers(old=False):
    source = (ROOT/'llm_controller/prompt_llm.py').read_text(encoding='utf-8')
    if old:
        fixed = "most_dangerous_info['distance to conflict (others)'] = conflict_group['vehicle_j distance to conflict']"
        if source.count(fixed) != 1:
            raise AssertionError('Expected exactly one distance-field fix')
        source = source.replace(fixed, fixed.replace("['vehicle_j distance to conflict']", "['vehicle_i distance to conflict']"))
    names = {'cal_ttcp','check_safety_with_conflict_vehicles','format_training_info','generate_comment'}
    nodes = [n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name in names]
    scope = dict(re=re,np=NS(sqrt=math.sqrt))
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'<actual-distance-helper>','exec'),scope)
    return scope


class Car:
    lane_index = ('o0','ir0',0)
    def __init__(self,number):
        self.number=number
    def __str__(self):
        return 'MDPVehicle #{}: [0 0]'.format(self.number)


class DistanceTests(unittest.TestCase):
    def test_both_ego_roles_only_correct_the_other_distance(self):
        old,new=helpers(True),helpers()
        i,j=Car(123),Car(456)
        env=NS(road=NS(network=NS(get_lane=lambda unused:NS(speed_limit=20))))
        for di,dj in [(10,14),(30,31),(500,510)]:
            group=dict(vehicle_i=i,vehicle_j=j,**{'vehicle_i speed':5,'vehicle_j speed':6,
                'vehicle_i distance to conflict':di,'vehicle_j distance to conflict':dj})
            for ego,other,own_distance,other_distance in [(i,j,di,dj),(j,i,dj,di)]:
                with self.subTest(di=di,ego=ego.number):
                    text='- You have conflict with {}. It is suggested that you should passes second.'.format(
                        str(other).split(':')[0])
                    before,prior=old['check_safety_with_conflict_vehicles'](ego,text,[group],env)
                    after,current=new['check_safety_with_conflict_vehicles'](ego,text,[group],env)
                    self.assertEqual(current['distance to conflict'],own_distance)
                    self.assertEqual(current['distance to conflict (others)'],other_distance)
                    self.assertEqual(before,after)
                    self.assertEqual({k:v for k,v in prior.items() if k!='distance to conflict (others)'},
                                     {k:v for k,v in current.items() if k!='distance to conflict (others)'})
                    args=({},'',{},dict(currentLaneID='lane',leftLane=None,rightLane=None),{},
                          dict(left_lane_change_safe=True,right_lane_change_safe=True),{},after)
                    self.assertEqual(old['format_training_info'](*args,prior),new['format_training_info'](*args,current))
                    for action in (1,3,4):
                        self.assertEqual(old['generate_comment']('equal close',action),
                                         new['generate_comment']('equal close',action))

    def test_empty_conflict_keeps_no_summary(self):
        env=NS(road=NS(network=NS(get_lane=lambda unused:NS(speed_limit=20))))
        self.assertEqual(helpers()['check_safety_with_conflict_vehicles'](Car(123),'',[],env),
                         helpers(True)['check_safety_with_conflict_vehicles'](Car(123),'',[],env))


class NegotiationTests(unittest.TestCase):
    def test_instruction_without_fixed_numeric_example(self):
        names={'3':'MDPVehicle #304','4':'MDPVehicle #929','5':'MDPVehicle #416'}
        pairs=[[5,3],[5,4]]
        prompt=strict_negotiation_instruction(names,pairs)
        instruction=prompt.split('\nMapping: ')[0]
        self.assertIsNone(re.search(r'\d',instruction))
        self.assertIn('every listed pair exactly once',instruction)
        self.assertTrue(prompt.endswith('Mapping: '+json.dumps(names)+'\nPairs: '+json.dumps(pairs)))
        self.assertIn('{"decisions":[]}',strict_negotiation_instruction({},[]))

    def test_pair_reversal_accepted_but_example_missing_duplicate_unknown_rejected(self):
        pairs=[[5,3],[5,4]]
        valid=dict(decisions=[dict(first_vehicle=3,second_vehicle=5),dict(first_vehicle=4,second_vehicle=5)])
        self.assertEqual(parse_negotiation(json.dumps(valid),pairs),valid['decisions'])
        for rows in [valid['decisions'][:1],valid['decisions']+[valid['decisions'][0]],
                     [dict(first_vehicle=3,second_vehicle=4)]]:
            with self.assertRaises(OutputValidationError):
                parse_negotiation(json.dumps(dict(decisions=rows)),pairs)

    def test_frozen_original_and_revised_cases_preserve_scenario_mapping_pairs(self):
        rows=json.loads((ROOT/'modification_reports/M32-negotiation-distance-fix/frozen-negotiation-cases.json').read_text())
        self.assertEqual(len(rows),6)
        for row in rows:
            prefix=row['old_prompt'].split('Return only JSON: ',1)[0]
            self.assertEqual(row['new_prompt'],prefix+strict_negotiation_instruction(row['context']['names'],row['context']['pairs']))
            self.assertEqual(row['old_prompt'].split('\nMapping: ')[1],row['new_prompt'].split('\nMapping: ')[1])
            self.assertIsNone(row['new_response'])


if __name__ == '__main__':
    unittest.main()
