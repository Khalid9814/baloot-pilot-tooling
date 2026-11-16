"""Actual original run observation before first GO; never publication authority.

One immutable Task-generation anchor binds its real admitted controller's held
source and run resource. Empty publisher registries cannot erase this run from
the terminal/reference barrier. Imported JSON cannot establish local custody.
"""
from pathlib import Path
import re
from . import records,run_custody as runs,producer_binding
from repair_lifecycle.records import digest

SCHEMA='task-canonical-run/v1'


def path(state,row):
    generation=row['generation']
    if not re.fullmatch('[0-9a-f]{32}',generation):raise ValueError('exact canonical run generation required')
    return records.member(state,'.task-close/canonical-runs/'+records.sid(row['task_code'])+'-'+generation+'.json')


def source(row):
    binding=row.get('producer_binding')
    if (not isinstance(binding,dict) or row.get('producer_binding_sha256')!=digest(binding) or
            binding.get('source_profile_digest')!=row['source_profile_ref']['digest']):
        raise ValueError('original admitted Task source controller observation unavailable')
    if (row.get('host')!='khalidWorks' or
            runs.identity(row['identity'])!=runs.identity(binding['actor'])):
        raise ValueError('canonical Task host or actor differs from original run controller')
    return binding


def capture(state,row,run):
    """Caller holds claim mutex; observe ORIGINAL actual controller, no flags."""
    state=records.root(state);run=Path(run)
    if row['host']!='khalidWorks':raise ValueError('authenticated remote canonical run observation required')
    binding=source(row);actor=runs.identity(binding['actor'])
    if actor!=runs.identity(row['identity']):raise ValueError('canonical run original controller changed')
    # Actual ancestry is required for this first binding. A later unrelated
    # terminal reader may only consume the retained read-only observation.
    producer_binding._actor(actor)
    if runs.identity(producer_binding.observe_idle(binding))!=actor:
        raise ValueError('original canonical run source controller differs')
    runinode=runs.qualified(state,run,run/'repo');resource=runs.lock_path(run)
    resourceinode,_=runs.shared_descriptor(actor['pid'],resource)
    value=dict(schema=SCHEMA,scope='local-only',host='khalidWorks',local_kernel=runs.local_binding(state),
        task_code=row['task_code'],generation=row['generation'],packet_sha256=records.packet(row),
        actoridentity=actor,producer_binding_sha256=row['producer_binding_sha256'],
        source_profile_sha256=row['source_profile_ref']['digest'],run=str(run),repo=str(run/'repo'),
        runinode=runinode,resource=str(resource),resourceinode=resourceinode)
    if (runs.qualified(state,run,run/'repo')!=runinode or
            runs.shared_descriptor(actor['pid'],resource)[0]!=resourceinode):
        raise ValueError('original canonical run changed during observation')
    if runs.identity(producer_binding.observe_idle(binding))!=actor:
        raise ValueError('original canonical source changed during run observation')
    value['id']=digest(value);target=path(state,row);old=records.load(target)
    if old is not None and old!=value:raise ValueError('immutable original canonical run conflict')
    if row.get('run') is not None and row.get('canonical_run_anchor')!=value['id']:
        raise ValueError('old canonical run lacks its original observed anchor; reconciliation required')
    if old is None:records.save(target,value)
    return value


def registered(state,row):
    """Validate exact protected registry, canonical Task and THIS local kernel."""
    state=records.root(state);actual=records.task(state,row['task_code'])
    if any(actual.get(k)!=row.get(k) for k in ('task_code','generation','host','identity','packet','run','source_profile_ref',
            'producer_binding','producer_binding_sha256','canonical_run_anchor')):
        raise ValueError('original canonical run differs from actual Task custody')
    row=actual;value=records.load(path(state,row));binding=source(row)
    fields={'schema','scope','host','local_kernel','task_code','generation','packet_sha256','actoridentity',
            'producer_binding_sha256','source_profile_sha256','run','repo','runinode','resource','resourceinode','id'}
    if (not isinstance(value,dict) or set(value)!=fields or value.get('schema')!=SCHEMA or value.get('scope')!='local-only' or
            value.get('host')!='khalidWorks' or value.get('local_kernel')!=runs.local_binding(state) or
            value.get('id')!=row.get('canonical_run_anchor') or
            digest({k:v for k,v in value.items() if k!='id'})!=value.get('id') or
            any(value.get(k)!=expected for k,expected in dict(task_code=row['task_code'],
                generation=row['generation'],packet_sha256=records.packet(row),run=row.get('run'),
                actoridentity=runs.identity(binding['actor']),producer_binding_sha256=row['producer_binding_sha256'],
                source_profile_sha256=row['source_profile_ref']['digest']).items())):
        raise ValueError('actual original canonical run registry unavailable or changed')
    run=Path(value['run'])
    current=runs.qualified(state,run,Path(value['repo']),missing=True)
    if current is not None and current!=value['runinode']:raise ValueError('canonical run directory inode changed')
    if (str(runs.lock_path(run))!=value['resource'] or
            runs.inode(Path(value['resource']))!=value['resourceinode']):
        raise ValueError('canonical run lifetime resource changed')
    return value
