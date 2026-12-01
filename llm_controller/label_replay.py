"""M34 frozen negotiation comparison; no simulator, memory service or writes."""
import json
from pathlib import Path
from .local_memory import canonical, text_hash
from .output_schema import (_object, _vehicle_id, _unique_object, parse_negotiation, label_mapping,
                            label_negotiation_checks, OutputValidationError)
from .qwen_step import strict_negotiation_instruction, label_negotiation_instruction

ROOT = Path(__file__).resolve().parents[1]


def require(ok,message):
    if not ok:
        raise ValueError(message)


def cases():
    source=ROOT/'modification_reports/M32-negotiation-distance-fix/frozen-negotiation-cases.json'
    contract=json.loads((ROOT/'validation/m34-source-contract.json').read_text())
    # Git stores LF; normalize checkout newlines before hashing on Windows/Linux.
    raw=source.read_text(encoding='utf-8')
    require(text_hash(raw)==contract['frozen_cases_sha256'],'Frozen negotiation cases changed')
    rows=json.loads(raw)
    require(len(rows)==6,'Expected six reviewed M24/M31 cases')
    result=[]
    # Seed14 failure first, followed by the other five fixed scenes; no resampling.
    for index in [5,0,1,2,3,4]:
        row=rows[index]
        context=row['context']
        prefix=row['old_prompt'].split('Return only JSON: ',1)[0]
        require(row['new_prompt']==prefix+strict_negotiation_instruction(context['names'],context['pairs']),
                'M32 control prompt differs from reviewed source')
        label_mapping({int(k):v for k,v in context['names'].items()})
        for mode in ('id-json','label-json'):
            prompt=row['new_prompt'] if mode=='id-json' else prefix+label_negotiation_instruction()
            result.append(dict(case_index=index,seed=row['seed'],step_id=row['step_id'],condition=mode,
                messages=[dict(role='system',content=prompt)],context=context,
                source=row['source'],source_sha256=row['source_sha256']))
    return result


def load_bundle(path,config):
    require(set(config)=={'format','counts'} and config['format']=='m34-negotiation-comparison-v1',
            'Unsupported comparison config')
    prepared=cases()
    require(isinstance(config['counts'],list) and len(config['counts'])==12,'Twelve token receipts required')
    for case,count in zip(prepared,config['counts']):
        require(set(count)=={'messages_sha256','input_tokens'} and
                count['messages_sha256']==text_hash(canonical(case['messages'])) and
                type(count['input_tokens']) is int and 0<count['input_tokens']<=2048-256,
                'Comparison token receipt mismatch')
        case['input_tokens']=count['input_tokens']
    return dict(config=config,cases=prepared,config_sha256=text_hash(path.read_text(encoding='utf-8')))


def id_checks(text,pairs,names):
    result=dict(json_valid=False,schema_valid=False,identity_values_valid=None,pairs_complete=None)
    try:
        # Same duplicate-key and root contract as production, no permissive parser.
        json.loads(text,object_pairs_hook=_unique_object)
        result['json_valid']=True
        data=_object(text,('decisions',))
        if not isinstance(data['decisions'],list) or any(not isinstance(d,dict) or
                set(d)!={'first_vehicle','second_vehicle'} for d in data['decisions']):
            raise OutputValidationError('Invalid decisions schema')
        result['schema_valid']=True
        result['identity_values_valid']=False
        valid_ids={int(k) for k in names}
        for d in data['decisions']:
            for key in ('first_vehicle','second_vehicle'):
                if _vehicle_id(d[key]) not in valid_ids:
                    raise OutputValidationError('Unknown simulation ID')
        result['identity_values_valid']=True
        result['pairs_complete']=False
        parse_negotiation(text,pairs)
        result['pairs_complete']=True
    except (ValueError,TypeError) as error:
        result['error']=str(error)
    return result


def validate_result(report):
    calls=report.get('calls',[])
    require(report.get('status')=='negotiation_comparison_completed' and
            report.get('actual_environment_steps')==0 and report.get('qwen_calls')==12 and len(calls)==12 and
            all('raw_response' in c and 'checks' in c for c in calls) and
            [c['condition'] for c in calls]==['id-json','label-json']*6,
            'Incomplete frozen negotiation comparison')


def run_comparison(bundle,transport,report,persist):
    require(transport.mode=='live' and transport.max_tokens==256,'Existing live Qwen transport required')
    report.update(status='running',replay_kind='m34-negotiation',actual_environment_steps=0,
        qwen_calls=0,calls=[],config_sha256=bundle['config_sha256'],
        limitation='Six fixed scenes, one request per format. No traffic, negotiation safety judgment or statistical effect claim. Parser rejections are retained observations, not repaired or retried.')
    for case in bundle['cases']:
        entry=dict(case,stage='negotiation')
        report['calls'].append(entry)
        report['qwen_calls']+=1
        persist(report)
        try:
            raw=transport.complete(case['messages'],'negotiation',case['context'])
            entry['raw_response']=raw
            context=case['context']
            if case['condition']=='label-json':
                labels=label_mapping({int(k):v for k,v in context['names'].items()})
                entry['checks']=label_negotiation_checks(raw,context['pairs'],labels)
                entry['checks']['identity_values_valid']=entry['checks']['label_values_valid']
            else:
                labels=None
                entry['checks']=id_checks(raw,context['pairs'],context['names'])
            try:
                entry['parsed_orders']=parse_negotiation(raw,context['pairs'],label_to_id=labels)
            except OutputValidationError as error:
                entry['parser_error']=str(error)
        except BaseException:
            report['status']='failed'
            raise
        finally:
            entry['api_response']=transport.last_response
            persist(report)
    report['summary']={mode:{key:sum(c['checks'].get(key) is True for c in report['calls'] if c['condition']==mode)
        for key in ('json_valid','schema_valid','identity_values_valid','pairs_complete')}
        for mode in ('id-json','label-json')}
    report['label_all_pairs_passed']=report['summary']['label-json']['pairs_complete']==6
    report['status']='negotiation_comparison_completed'
    persist(report)
