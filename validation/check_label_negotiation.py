"""M34 exact-label JSON parser and orchestration, stdlib doubles only."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'validation'))
from llm_controller.output_schema import (parse_negotiation,OutputValidationError,label_mapping,
                                         label_negotiation_checks)
from llm_controller.qwen_step import run_step,label_negotiation_instruction
from llm_controller.qwen_transport import FixtureReplies
from validation.check_qwen_single_step import FlowTests
from validation.run_qwen_live_session import traffic_args
from llm_controller import label_replay


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.names={3:'MDPVehicle #304',4:'MDPVehicle #929',5:'MDPVehicle #416',0:'IDMVehicle #136'}
        self.labels=label_mapping(self.names)
        self.pairs=[[5,3],[5,4]]
        self.rows=[dict(second_vehicle='MDPVehicle #416',first_vehicle='MDPVehicle #304'),
                   dict(second_vehicle='MDPVehicle #416',first_vehicle='MDPVehicle #929')]

    def parse(self,rows):
        return parse_negotiation(json.dumps(dict(decisions=rows),indent=3),self.pairs,label_to_id=self.labels)

    def test_whitespace_field_order_and_display_number_not_simulation_id(self):
        expected=[dict(first_vehicle=3,second_vehicle=5),dict(first_vehicle=4,second_vehicle=5)]
        self.assertEqual(self.parse(self.rows),expected)
        for separators in [(',',':'),(', ',': ')]:
            text=json.dumps(dict(decisions=self.rows),separators=separators)
            self.assertEqual(parse_negotiation(text,self.pairs,label_to_id=self.labels),expected)

    def test_invalid_and_unknown_labels(self):
        for value in ['MDPVehicle #416: [26.04 -2.00]','<label_of_vehicle_passing_first>',
                      'MDPVehicle416','MDPVehicle #999',' MDPVehicle #416','MDPVehicle #416 ',5,True,None]:
            rows=copy.deepcopy(self.rows);rows[0]['second_vehicle']=value
            with self.subTest(value=value),self.assertRaises(OutputValidationError):
                self.parse(rows)

    def test_wrong_pair_self_duplicate_and_missing(self):
        wrong=[dict(first_vehicle='MDPVehicle #304',second_vehicle='MDPVehicle #929')]
        same=[dict(first_vehicle='MDPVehicle #416',second_vehicle='MDPVehicle #416')]
        reverse=dict(first_vehicle='MDPVehicle #416',second_vehicle='MDPVehicle #304')
        for rows in [wrong,same,self.rows[:1],self.rows+[reverse]]:
            with self.assertRaises(OutputValidationError):self.parse(rows)

    def test_json_schema_duplicate_keys_wrappers_and_extra_fields_rejected(self):
        for text in ['{"decisions":[],"decisions":[]}', '[]', '{"decisions":{}}',
                     '```json\n{"decisions":[]}\n```','Final Answer: {"decisions":[]}',
                     '{"decisions":[{"first_vehicle":"MDPVehicle #416","second_vehicle":"MDPVehicle #304","extra":1}]}']:
            with self.subTest(text=text),self.assertRaises(OutputValidationError):
                parse_negotiation(text,self.pairs,label_to_id=self.labels)

    def test_empty_and_single_hdv_pair(self):
        self.assertEqual(parse_negotiation('{"decisions":[]}',[],label_to_id=self.labels),[])
        text='{"decisions":[{"second_vehicle":"IDMVehicle #136","first_vehicle":"MDPVehicle #416"}]}'
        self.assertEqual(parse_negotiation(text,[[0,5]],label_to_id=self.labels),[dict(first_vehicle=5,second_vehicle=0)])

    def test_mapping_unique_and_valid_before_inversion(self):
        for mapping in [{3:'MDPVehicle #416',4:'MDPVehicle #416'}, {True:'MDPVehicle #416'},
                        {3:'MDPVehicle #416: [0 0]'}]:
            with self.assertRaises(OutputValidationError):label_mapping(mapping)
        with self.assertRaises(OutputValidationError):
            parse_negotiation('{"decisions":[]}',[],label_to_id={'MDPVehicle #416':3,'MDPVehicle #304':3})
        with self.assertRaises(OutputValidationError):
            parse_negotiation('{"decisions":[]}',[[3,9]],label_to_id=self.labels)

    def test_modes_do_not_guess_or_fallback(self):
        with self.assertRaises(OutputValidationError):
            parse_negotiation(json.dumps(dict(decisions=self.rows)),self.pairs)
        with self.assertRaises(OutputValidationError):
            parse_negotiation('{"decisions":[{"first_vehicle":3,"second_vehicle":5}]}',self.pairs,label_to_id=self.labels)

    def test_diagnostic_stages_distinguish_failure_types(self):
        check=lambda text:label_negotiation_checks(text,self.pairs,self.labels)
        self.assertFalse(check('invalid')['json_valid'])
        self.assertFalse(check('[]')['schema_valid'])
        rows=copy.deepcopy(self.rows);rows[0]['first_vehicle']='MDPVehicle #999'
        result=check(json.dumps(dict(decisions=rows)))
        self.assertTrue(result['json_valid']);self.assertEqual(result['vehicle_labels_matched'],3)
        self.assertFalse(result['label_values_valid']);self.assertIsNone(result['pairs_complete'])
        result=check(json.dumps(dict(decisions=self.rows[:1])))
        self.assertTrue(result['label_values_valid']);self.assertFalse(result['pairs_complete'])
        self.assertTrue(check(json.dumps(dict(decisions=self.rows)))['pairs_complete'])


class LabelFlowTests(FlowTests):
    def transport(self,bad=False):
        transport=FixtureReplies('strict')
        original=transport.complete
        def complete(messages,stage,context):
            if stage != 'negotiation':return original(messages,stage,context)
            rows=[]
            for a,b in context['pairs']:
                a,b=sorted((a,b))
                rows.append(dict(second_vehicle=context['names'][b],first_vehicle=context['names'][a]))
            if bad:rows[0]['first_vehicle']='MDPVehicle #999'
            return json.dumps(dict(decisions=rows),indent=2)
        transport.complete=complete
        return transport

    def test_label_mode_converts_before_original_bridge_and_preserves_action_prompts(self):
        self.run_flow(FixtureReplies('strict'))
        prior=[c['messages'] for c in self.report['calls'][1:]]
        self.setUp()
        run_step(self.env,self.negotiation,self.action,self.transport(),self.report,
                 parser_mode='strict',episode_id='offline-test',negotiation_format='label-json')
        self.assertEqual(prior,[c['messages'] for c in self.report['calls'][1:]])
        entry=self.report['calls'][0]
        self.assertTrue(entry['label_json_checks']['pairs_complete'])
        self.assertEqual(entry['parsers']['strict']['value'],[dict(first_vehicle=3,second_vehicle=4)])
        prompt=entry['messages'][0]['content']
        self.assertNotIn('\nMapping:',prompt);self.assertNotIn('\nPairs:',prompt)
        self.assertIn(label_negotiation_instruction(),prompt)
        self.assertEqual(self.steps,[])

    def test_empty_label_skips_model_and_preserves_empty_id_action_prompts(self):
        self.negotiation.detect_conflicts=lambda env: {v:{} for v in self.cars}
        self.run_flow(FixtureReplies('strict'))
        prior=[c['messages'] for c in self.report['calls'][1:]]
        self.assertEqual(self.report['calls'][0]['stage'],'negotiation')
        self.setUp()
        self.negotiation.detect_conflicts=lambda env: {v:{} for v in self.cars}
        transport=FixtureReplies('strict')
        normal=transport.complete
        def complete(messages,stage,context):
            if stage=='negotiation':
                self.fail('M35 failing empty request must not reach transport')
            return normal(messages,stage,context)
        transport.complete=complete
        run_step(self.env,self.negotiation,self.action,transport,self.report,
            parser_mode='strict',episode_id='offline-test',negotiation_format='label-json')
        self.assertEqual(prior,[c['messages'] for c in self.report['calls']])
        self.assertEqual(self.report['negotiation_resolution']['context']['pairs'],[])

    def test_conflict_empty_conflict_transition_and_statistics(self):
        from llm_controller.qwen_episode import parser_counts
        transport=self.transport()
        normal=transport.complete
        seen=[]
        def complete(messages,stage,context):
            seen.append(stage)
            if stage=='negotiation':
                self.assertTrue(context['pairs'], 'Empty scene must never reach model')
            return normal(messages,stage,context)
        transport.complete=complete
        detect=self.negotiation.detect_conflicts
        reports=[]
        for empty in (False,True,False):
            self.negotiation.detect_conflicts=(lambda env: {v:{} for v in self.cars}) if empty else detect
            report={}
            run_step(self.env,self.negotiation,self.action,transport,report,
                parser_mode='strict',episode_id='offline-test',negotiation_format='label-json')
            reports.append(report)
        self.assertEqual(seen.count('negotiation'),2)
        self.assertEqual(seen.count('action'),6)
        empty=reports[1]
        self.assertEqual(empty['negotiation_resolution']['decisions'],[])
        self.assertFalse(empty['negotiation_resolution']['sent_to_model'])
        self.assertTrue(all(c['stage']=='action' for c in empty['calls']))
        self.assertNotIn('raw_response',empty['negotiation_resolution'])
        counts=parser_counts(reports)
        self.assertEqual(counts['negotiation']['attempted'],2)
        self.assertEqual(counts['negotiation']['program_empty_decisions'],1)
        self.assertEqual(counts['negotiation']['strict_parsed'],2)
        self.assertEqual(self.steps,[])

    def test_bad_label_stops_before_actions(self):
        with self.assertRaisesRegex(OutputValidationError,'Unknown vehicle label'):
            run_step(self.env,self.negotiation,self.action,self.transport(True),self.report,
                parser_mode='strict',episode_id='offline-test',negotiation_format='label-json')
        self.assertEqual(len(self.report['calls']),1)
        self.assertIn('#999',self.report['calls'][0]['raw_response'])
        self.assertEqual(self.steps,[])


class EntryTests(unittest.TestCase):
    def test_explicit_project_option_and_unchanged_default(self):
        old=traffic_args(Path('run'),'strict',0,project_entry=True)
        new=traffic_args(Path('run'),'strict',0,project_entry=True,negotiation_format='label-json')
        self.assertEqual(new,old+['--negotiation-format','label-json'])
        for options in [dict(),dict(project_entry=True,parser_mode='legacy')]:
            parser=options.pop('parser_mode','strict')
            with self.assertRaises(ValueError):
                traffic_args(Path('run'),parser,0,negotiation_format='label-json',**options)


class ComparisonTests(unittest.TestCase):
    def bundle(self):
        cases=label_replay.cases()
        config=dict(format='m34-negotiation-comparison-v1',counts=[dict(
            messages_sha256=label_replay.text_hash(label_replay.canonical(c['messages'])),input_tokens=100)
            for c in cases])
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'config.json';path.write_text(json.dumps(config))
            return label_replay.load_bundle(path,config)

    def transport(self,bad=False,timeout=False):
        calls=[]
        def complete(messages,stage,context):
            calls.append(messages)
            self.assertEqual(stage,'negotiation')
            if timeout:raise TimeoutError('offline test timeout')
            if bad and len(calls)==1:return '{"decisions":[]}'
            is_label='<label_of_vehicle_passing_first>' in messages[0]['content']
            rows=[]
            for first,second in context['pairs']:
                if is_label:first,second=context['names'][str(first)],context['names'][str(second)]
                rows.append(dict(second_vehicle=second,first_vehicle=first))
            return json.dumps(dict(decisions=rows),indent=2)
        return NS(mode='live',max_tokens=256,last_response={'saved':True},complete=complete),calls

    def test_six_same_scenes_twelve_requests_no_mapping_exposed_in_label_prompt(self):
        bundle=self.bundle();self.assertEqual(len(bundle['cases']),12)
        self.assertEqual((bundle['cases'][0]['seed'],bundle['cases'][0]['step_id']),(14,24))
        for first,second in zip(bundle['cases'][::2],bundle['cases'][1::2]):
            self.assertEqual(first['context'],second['context'])
            self.assertNotIn('\nMapping:',second['messages'][0]['content'])
            self.assertNotIn('\nPairs:',second['messages'][0]['content'])
        transport,calls=self.transport()
        report={}
        label_replay.run_comparison(bundle,transport,report,lambda r:None)
        label_replay.validate_result(report)
        self.assertEqual(len(calls),12)
        self.assertEqual(report['summary']['label-json']['pairs_complete'],6)
        self.assertTrue(report['label_all_pairs_passed'])
        self.assertEqual(report['actual_environment_steps'],0)
        self.assertTrue(all(c['api_response']=={'saved':True} for c in report['calls']))

    def test_parser_rejection_is_recorded_once_and_comparison_continues(self):
        transport,calls=self.transport(bad=True);report={}
        label_replay.run_comparison(self.bundle(),transport,report,lambda r:None)
        label_replay.validate_result(report)
        self.assertEqual(len(calls),12)
        self.assertIn('parser_error',report['calls'][0])
        self.assertEqual(report['summary']['id-json']['pairs_complete'],5)

    def test_transport_failure_stops_without_retry(self):
        transport,calls=self.transport(timeout=True);report={}
        with self.assertRaises(TimeoutError):
            label_replay.run_comparison(self.bundle(),transport,report,lambda r:None)
        self.assertEqual(len(calls),1);self.assertEqual(report['status'],'failed')
        with self.assertRaises(ValueError):label_replay.validate_result(report)

    def test_token_receipt_change_rejected(self):
        bundle=self.bundle();config=bundle['config'];config['counts'][0]['input_tokens']=2000
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'config.json';path.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError,'token receipt'):
                label_replay.load_bundle(path,config)


if __name__ == '__main__':
    unittest.main()
