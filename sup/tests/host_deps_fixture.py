"""Complete compatible host telemetry for parser and health consumer tests."""
import json
from host_prerequisites import TOOLS

def healthy():
    versions={'python3':'Python 3.12.3','node':'v24.21.0','npm':'11.6.0','git':'git version 2.43.0','flutter':'Flutter 3.44.1'}
    versions.update({name:'PostgreSQL 18.1' for name in ('initdb','pg_ctl','createdb','psql')})
    tools={name:dict(name=name,path='/fixture/bin/'+name,version=versions.get(name,'1.0'),compatible=True,status='present',error='') for name in TOOLS}
    return ''.join(name+' present\n' for name in TOOLS)+'# HOST-DEPS: '+json.dumps(dict(version=1,tools=tools))+'\n'
