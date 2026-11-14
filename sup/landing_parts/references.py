"""Landing references; explicit call-time context preserves public dependency seams."""


def fenced_command(_module_context, /, command):
    try:words=_module_context['shlex'].split(command)
    except ValueError:return False
    # Only a direct Python launcher invocation is accepted, never a shell
    # wrapper, another Exec command or an arbitrary occurrence in an argument.
    return (len(words)>=4 and words[0]=='/usr/bin/python3' and words[1]=='-B' and
            words[2]=='/home/khalid/work/baloot-autopilot3/sup/run-landed.py' and
            words[3] in _module_context['ENTRIES'] and not any(c in command for c in (';', '|', '&', '\n')))


def service_properties(_module_context, /, text):
    """Read the reviewed INI subset with the stdlib; retain repeated sections.

    Repeated keys within a section and systemd-only escape syntaxes refuse:
    unsupported syntax must never silently lose a hardening property in smoke.
    """
    result=[]
    for section in _module_context['re'].split(r'(?m)(?=^\[)',text):
        if not section.lstrip().startswith('['):continue
        parser=_module_context['configparser'].ConfigParser(interpolation=None,delimiters=('=',),
                                        empty_lines_in_values=False)
        parser.optionxform=str
        parser.read_string(section)
        if parser.has_section('Service'):
            for key,value in parser.items('Service'):
                if '\\' in value or '\n' in value:
                    raise ValueError('unsupported reviewed service syntax: '+key)
                result.append((key,value))
    return result


def check_unit_launchers(_module_context, /, units):
    for unit in _module_context['FENCED_UNITS']:
        path=units/(unit+'.service')
        props=_module_context['service_properties'](path.read_text())
        for key,value in props:
            if key not in _module_context['LAUNCH_PROPERTIES']:
                raise ValueError(f'launcher capability conflict or unreviewed property: {path.name}: {key}={value}; bwrap requires user/mount namespaces')
        commands=[v for k,v in props if k=='ExecStart']
        if len(commands)!=1 or not _module_context['fenced_command'](commands[0]):
            raise ValueError('invalid fenced ExecStart: '+path.name)
        entry=_module_context['shlex'].split(commands[0])[3]
        if entry!=_module_context['SERVICE_ENTRIES'][_module_context['FENCED_UNITS'].index(unit)]:
            raise ValueError('unit launcher entry mismatch: '+path.name)
        if entry=='sup/owner_telegram.py':
            values=dict(props)
            if values.get('NoNewPrivileges')!='yes' or values.get('UMask')!='0077':
                raise ValueError('owner launcher requires NoNewPrivileges=yes and UMask=0077')


def references_tree(_module_context, /, text):
    if text.lstrip().startswith(('Description=','Documentation=')):return False
    # Boundary-aware: proxy-relay, codex-tasks itself and physical conductor code
    # are independent. Direct references to mutable conductor data still refuse.
    roots=r'(?:baloot-autopilot3|codex-tasks/(?:devtools|sknana-tools|localci|heavy\.sh))'
    if _module_context['re'].search(r'(?<![\w.-])'+roots+r'(?![\w-])',text):return True
    # Cron/shell commands may cd to the physical tools root before naming an
    # alias relatively. Independent proxy/dispatcher paths remain exempt.
    if 'codex-tasks' in text and _module_context['re'].search(r'(?<![\w.-])(?:devtools|sknana-tools|localci|heavy\.sh)(?![\w-])',text):return True
    # Consume path tokens, never shell punctuation. Keep physical conductor code
    # independent while fencing direct mutable data (including bare ACTIONS).
    for member in _module_context['re'].findall(r'(?<![\w.-])codex-tasks/conductor/([\w./-]+)(?![\w-])',text):
        path=_module_context['Path'](member)
        if _module_context['mutable_member'](path) or 'ACTIONS' in path.parts or path.suffix.lower() in ('.json','.yaml','.yml','.md'):return True
    return False


def reference_prerequisites(_module_context, /, services, cron_root, user_crontab):
    rows=[]
    def add(kind,path,why,remedy):rows.append(_module_context['issue'](kind,path,why,remedy))
    for root in (services,cron_root):
        if not root.is_dir():add('inventory',root,'missing service/cron inventory directory','Supply the complete actual readable inventory directory.')
    for unit in _module_context['FENCED_UNITS']:
        if not (services/(unit+'.service')).is_file():
            add('missing-unit',unit,'missing fenced service','Install reviewed units/'+unit+'.service while paused; systemctl --user daemon-reload.')
    seen=set();errors=[];members=_module_context['walk_members'](services,errors)
    for error in errors:add('inventory',services,str(error),'Supply a complete readable service inventory without directory symlinks.')
    def unit_name(path):
        return next((p.name[:-2] for p in path.parents if p.name.endswith('.service.d')),path.name)
    groups={}
    for path in members:
        if path.suffix in ('.service','.conf') and path.is_file():
            try:
                lines=[line.strip() for line in path.read_text().replace('\\\n',' ').splitlines()
                       if line.strip() and not line.lstrip().startswith(('#',';'))]
                groups.setdefault(unit_name(path),[]).extend(lines)
            except (OSError,UnicodeError):pass  # reported in the full pass below
    related={u+'.service' for u in _module_context['FENCED_UNITS']}
    for name,lines in groups.items():
        if any(_module_context['references_tree'](line) for line in lines):related.add(name)
        working_dirs=[line.split('=',1)[1].lstrip('-') for line in lines if line.startswith('WorkingDirectory=')]
        for line in lines:
            if not line.startswith('Exec') or '=' not in line:continue
            try:words=_module_context['shlex'].split(line.split('=',1)[1])
            except ValueError:words=[]
            if any(_module_context['references_tree'](_module_context['os'].path.normpath(str(_module_context['Path'](wd)/word))) for wd in working_dirs for word in words if not word.startswith(('/','-'))):related.add(name)
    for path in members:
        if not path.is_file() or path.suffix not in ('.service','.conf'):continue
        try:
            real=path.resolve(strict=True)
            if real in seen:continue
            seen.add(real)
            lines=[line.strip() for line in path.read_text().replace('\\\n',' ').splitlines()
                   if line.strip() and not line.lstrip().startswith(('#',';'))]
        except (OSError,UnicodeError) as error:
            add('inventory',path,str(error),'Supply readable complete service inventory.');continue
        # Resolve relative command dependencies beneath WorkingDirectory. This
        # catches `WorkingDirectory=.../codex-tasks; ExecStart=bash devtools/x`
        # without treating conductor/dispatcher.py as aliased code.
        working=next((line.split('=',1)[1].lstrip('-') for line in lines if line.startswith('WorkingDirectory=')),None)
        working_dirs=[working] if working else [line.split('=',1)[1].lstrip('-') for line in groups.get(unit_name(path),[]) if line.startswith('WorkingDirectory=')]
        for working in working_dirs:
            for line in list(lines):
                if line.startswith('Exec'):
                    try:words=_module_context['shlex'].split(line.split('=',1)[1])
                    except ValueError:words=[]
                    lines.extend(_module_context['os'].path.normpath(str(_module_context['Path'](working)/word)) for word in words if not word.startswith(('/','-')))
        commands=[line.split('=',1)[1] for line in lines if line.startswith('Exec') and '=' in line]
        required=path.name.removesuffix('.service') in _module_context['FENCED_UNITS']
        parent_unit=next((p.name[:-2] for p in path.parents if p.name.endswith('.service.d')),None)
        relevant=required or parent_unit in related or any(_module_context['references_tree'](line) for line in lines)
        if relevant and (required or parent_unit in related or any(_module_context['fenced_command'](command) for command in commands)):
            try:
                for key,value in _module_context['service_properties'](path.read_text()):
                    if key not in _module_context['LAUNCH_PROPERTIES']:
                        add('launcher-capability',path,'bwrap namespace capability conflict or unreviewed property: '+key,
                            'Use the reviewed base unit; keep filesystem hardening in the launcher so user systemd does not enter an implicit user namespace.')
            except (_module_context['configparser'].Error,ValueError) as error:
                add('launcher-capability',path,str(error),'Fold unsupported directives into a reviewed base unit and rerun both gates.')
        if path.suffix=='.conf' and commands and relevant:
            add('exec-override',path,'service Exec override must be reviewed',
                'Fold Exec directives into the reviewed base unit; retain the old drop-in outside systemd inventory; daemon-reload while paused.')
        elif (required or any(_module_context['references_tree'](line) for line in lines)) and not (parent_unit=='baloot-owner-telegram.service' and path.name=='write-paths.conf'):
            if not commands or not all(_module_context['fenced_command'](command) for command in commands):
                add('unfenced-unit',path,'unfenced service reference',
                    'Install the corresponding reviewed fenced base unit from candidate units/ while paused and daemon-reload; for extra dependencies review a fenced launcher before bootstrap.')
        if parent_unit=='baloot-owner-telegram.service' and any(line.startswith('ReadWritePaths=') and 'baloot-autopilot3/' in line for line in lines):
            add('obsolete-write-paths',path,'drop-in grants writes to generation placeholders',
                'Install reviewed units/baloot-owner-telegram.service granting ap3-landed/runtime (including baloot-log.txt and .prep-claim.lock); retain write-paths.conf outside systemd inventory and daemon-reload while paused.')
    cron=[]
    try:
        if user_crontab is None:
            result=_module_context['subprocess'].run(['crontab','-l'],capture_output=True,text=True)
            if result.returncode and 'no crontab for' not in result.stderr.lower():
                add('cron-inventory','user crontab','cannot inventory user crontab',
                    'Supervisor exports complete crontab -l to a readable file (empty only if no crontab exists); rerun with --user-crontab /absolute/export.')
            else:cron.append(('user crontab',result.stdout))
        else:cron.append((str(user_crontab),user_crontab.read_text()))
    except OSError as error:add('cron-inventory',user_crontab or 'user crontab',str(error),'Provide a complete readable supervisor-exported --user-crontab.')
    errors=[];paths=[cron_root/'crontab']
    for path in cron_root.glob('cron.*'):
        if path.is_dir():paths.extend(_module_context['walk_members'](path,errors))
        else:paths.append(path)
    for error in errors:add('cron-inventory',cron_root,str(error),'Supply a complete readable cron inventory.')
    for path in sorted(paths):
        if path.is_file():
            try:cron.append((str(path),path.read_text()))
            except (OSError,UnicodeError) as error:add('cron-inventory',path,str(error),'Make the full cron inventory readable; do not omit entries.')
    for name,text in cron:
        for number,line in enumerate(text.splitlines(),1):
            if not line.lstrip().startswith('#') and _module_context['references_tree'](line):
                add('unfenced-cron',str(name)+':'+str(number),'unfenced cron reference',
                    'Supervisor migrates this pilot/aliased-code dependency to a reviewed fenced unit while paused; retain original cron entry in audit evidence.')
    return rows


def verify_references(_module_context, /, services, cron_root, user_crontab):
    rows=_module_context['reference_prerequisites'](services,cron_root,user_crontab)
    if rows:raise _module_context['Prerequisites'](rows)


def bootstrap_prerequisites(_module_context, /, tree, live, base, deployment, services, companions, cron_root, user_crontab):
    rows=[]
    def check(kind,path,fn,remedy):
        try:fn()
        except (OSError,ValueError,_module_context['subprocess'].SubprocessError) as error:rows.append(_module_context['issue'](kind,path,str(error),remedy))
    if live.is_symlink() or not live.is_dir() or (deployment/'current').exists():
        rows.append(_module_context['issue']('bootstrap-layout',live,'bootstrap requires the original live directory and no current generation',
                          'Use normal landing for an existing generation; otherwise supervisor reconciles the retained bootstrap transaction.'))
    if live.is_dir():
        # Per-member checks collect every runtime collision/symlink/device issue.
        ancestor=deployment
        while not ancestor.exists():ancestor=ancestor.parent
        device=ancestor.stat().st_dev
        for name in ('',*_module_context['runtime_names'](live)):
            source=live/name;target=deployment/'runtime'/name
            if source.is_symlink() or (source.exists() and (source.stat().st_dev!=device or _module_context['os'].path.ismount(source))) or (name and source.exists() and (target.exists() or target.is_symlink())):
                rows.append(_module_context['issue']('runtime-layout',source,'bootstrap runtime symlink/crosses filesystem or is mounted/destination already exists',
                                  'Supervisor explicitly reconciles runtime custody on the deployment filesystem, preserving lock inodes; do not copy or unlink held locks.'))
    check('companion-inventory',companions,lambda:rows.extend(_module_context['companion_prerequisites'](companions)),'Restore complete readable physical companion directories.')
    if not (companions/'conductor').is_dir():rows.append(_module_context['issue']('companion-layout',companions/'conductor','missing companion directory','Restore the complete physical conductor directory; it remains writable and is never aliased.'))
    ancestor=deployment
    while not ancestor.exists():ancestor=ancestor.parent
    for name in (*_module_context['ALIAS_DIRS'],'heavy.sh'):
        path=companions/name
        if path.exists() and (path.stat().st_dev!=ancestor.stat().st_dev or _module_context['os'].path.ismount(path)):
            rows.append(_module_context['issue']('companion-device',path,'companion alias exchange requires same filesystem and no mount',
                              'Supervisor reconciles the code-directory/deployment filesystem arrangement while preserving runtime lock custody before bootstrap.'))
    heavy=companions/'heavy.sh'
    if heavy.is_symlink() or (heavy.exists() and not heavy.is_file()):rows.append(_module_context['issue']('companion-layout',heavy,'heavy.sh must be regular reviewed code','Restore the reviewed regular heavy.sh before bootstrap.'))
    check('reference-inventory',services,lambda:rows.extend(_module_context['reference_prerequisites'](services,cron_root,user_crontab)),'Provide complete readable service and cron inventories.')
    def live_diff():
        common=_module_context['git'](tree,'rev-parse','--path-format=absolute','--git-common-dir')
        prefix=['git','--git-dir='+common,'--work-tree='+str(live)]
        result=_module_context['subprocess'].run(prefix+['diff','--name-only',base,'--'],capture_output=True,text=True)
        if result.returncode:raise ValueError('cannot inventory live tracked changes: '+result.stderr)
        for name in result.stdout.splitlines():rows.append(_module_context['issue']('live-tracked-change',live/name,'live tree has uncommitted tracked changes from tooling HEAD',
            'Supervisor retains held edits as audit evidence and ports them to their assigned candidate batch, then restores this path to tooling HEAD while paused.'))
        for name in _module_context['run'](prefix+['ls-files','--others','--exclude-standard']).decode().splitlines():
            rows.append(_module_context['issue']('live-untracked-change',live/name,'live tree has uncommitted/untracked changes',
                              'Supervisor retains this member outside the live source tree and includes executable changes in a reviewed candidate batch.'))
    check('live-inventory',live,live_diff,'Provide a complete readable live source inventory against tooling HEAD.')
    for path in (deployment/'bootstrap-previous',*[deployment/'bootstrap-companions'/n for n in (*_module_context['ALIAS_DIRS'],'heavy.sh')]):
        if path.exists() or path.is_symlink():rows.append(_module_context['issue']('bootstrap-backup',path,'bootstrap backup already exists','Supervisor reconciles the retained transaction; never overwrite or delete its backup.'))
    for row in rows:
        if row['class_']=='archive-relocation':row['remedy']=row['remedy'].replace('<candidate>',_module_context['shlex'].quote(str(tree)))
        if row['class_']=='unfenced-unit' and _module_context['Path'](row['path']).name in {u+'.service' for u in _module_context['FENCED_UNITS']}:
            row['remedy']=f"While paused, retain the installed unit outside systemd inventory, install {tree/'units'/_module_context['Path'](row['path']).name}, then run systemctl --user daemon-reload."
    return rows


def verify_bootstrap(_module_context, /, *args, **kwargs):
    rows=_module_context['bootstrap_prerequisites'](*args,**kwargs)
    if rows:raise _module_context['Prerequisites'](rows)
