"""Provider: transport methods; dependencies resolve through the public entry."""


class TransportMethods:
    def review_file(self, path, *, _module_context):
        path=_module_context['Path'](path)
        raw=self.file(path,missing=b'')
        if path.name in {'system.md','standing-lessons.md','review_publishers.py'}:
            self.inputs['review-policy:'+path.name]=raw
        return raw

    def exclusion_policy(self, *, _module_context):
        from light_gate_policy import load_exclusions
        try:
            codes=load_exclusions(self.state/'no-light-gate-codes',self.file)
            self.inputs['exclusions-valid']=b'1'
            return codes
        except (OSError,ValueError):
            self.inputs['exclusions-valid']=b'0'
            return None  # heavy evidence remains usable; no light waiver

    def file(self, path, missing=None, *, _module_context):
        path=_module_context['Path'](path)
        state=_module_context['Path'](getattr(self,'state',''))
        if path.parent in (state/'plan-scope-proof-files',state/'plan-scope-artifacts'):
            from scope_production.storage import read_regular
            from scope_production.proofs import MEMBER_LIMIT
            from scope_production.contract import MAX_TOTAL_BYTES
            limit=MEMBER_LIMIT if path.parent.name=='plan-scope-proof-files' else MAX_TOTAL_BYTES
            raw=read_regular(path,limit);self.inputs[str(path)]=raw;return raw
        if path.is_symlink():raise ValueError('symlinked evidence file')
        if path.exists() and not _module_context['stat'].S_ISREG(path.stat().st_mode):raise ValueError('evidence file is not regular')
        if not path.exists() and missing is not None:raw=missing
        else:raw=path.read_bytes()
        self.inputs[str(path)]=raw
        return raw

    def api(self, path, pages=False, fresh=False, *, _module_context):
        key='github:'+path+(':pages' if pages else '')
        if not fresh and key in self.memo:return self.memo[key]
        if not fresh:
            cached=self.merged_memo(path,pages,key)
            if cached is not None:return cached
        chunks=[];page=1
        while True:
            target=path+('&' if '?' in path else '?')+'page='+str(page) if pages else path
            r,value=self.api_page(target)
            if not pages:
                data=value;self.inputs[key]=r.stdout;break
            if not isinstance(value,list) or len(value)>100:raise ValueError('incomplete API page')
            chunks.append(value)
            if len(value)<100:
                self.inputs[key]=_module_context['json'].dumps(chunks).encode();data=[row for chunk in chunks for row in chunk];break
            page+=1
        if _module_context['re'].fullmatch(r'pulls/[1-9][0-9]*',path) and self.memo.get(key)!=data:
            self.memo.pop(key+'/files?per_page=100:pages',None)
        self.memo[key]=data
        self.merged_memo(path,pages,key,write=True)
        return data

    def api_page(self, target, *, _module_context):
        for attempt in range(1,4):
            self.api_budget=getattr(self,'api_budget',500)
            if self.api_budget<=0:raise ValueError('REST evidence budget exhausted')
            self.api_budget-=1
            try:
                r=_module_context['subprocess'].run(['bash','-c','source "$1" || exit; export GH_NOCACHE=1; _gh_call "${@:2}"',
                                  'plan-evidence',str(_module_context['SUP']/'ghwrap.sh'),'api',f'repos/{_module_context['REPO']}/{target}','--include'],
                                 capture_output=True,timeout=120)
                stderr=r.stderr or b''
                if r.stdout.startswith(b'HTTP/'):
                    response=_module_context['io'].BytesIO(r.stdout);status=response.readline()
                    try:headers=_module_context['parse_headers'](response)
                    except _module_context['HTTPException']:
                        raise ValueError(f'GitHub evidence unreadable: {target} ({attempt} attempts): malformed headers; {_module_context['stderr_excerpt'](stderr)}') from None
                    r.stdout=response.read()
                    stderr+=b'\n'+status
                    if headers.get('Retry-After') is not None:
                        stderr+=b'\nRetry-After: '+headers['Retry-After'].encode()
                delay=_module_context['retry_delay'](stderr,attempt) if r.returncode==1 else None
            except _module_context['subprocess'].TimeoutExpired as exc:
                stderr=b'gh subprocess timeout\n'+(exc.stderr or b'');delay=min(5,2**(attempt-1))
                r=None
            message=f'GitHub evidence unreadable: {target} ({attempt} attempts): {_module_context['stderr_excerpt'](stderr)}'
            if r is not None and not r.returncode:
                try:return r,_module_context['json'].loads(r.stdout)
                except ValueError:raise ValueError(message+'; malformed JSON') from None
            if delay is None or attempt==3:raise ValueError(message)
            if self.api_budget<=0:raise ValueError('REST evidence budget exhausted; '+message)
            _module_context['time'].sleep(delay)

    def merged_memo(self, path, pages, key, write=False, *, _module_context):
        match=_module_context['re'].fullmatch(r'pulls/([1-9][0-9]*)(/files\?per_page=100)?',path)
        if not match or pages!=bool(match[2]):return None
        n=int(match[1]);prkey=f'github:pulls/{n}'
        # A current PR observation (including an unmerged one) supersedes the list.
        pr=self.memo.get(prkey)
        if pr is None:
            if any(p.get('number')==n for p in getattr(self,'open_prs',[])):return None
            pr=next((p for p in getattr(self,'merged',[]) if p.get('number')==n),None)
        binding=self.merged_binding(pr)
        if binding is None:return None
        memo=_module_context['Path'].home()/'.cache'/'baloot-merged'/f'pr-{n}-{binding[0]}-{binding[1]}-{"files" if pages else "record"}.json.gz'
        try:
            if not write:
                if memo.is_symlink():return None
                record=_module_context['json'].loads(_module_context['gzip'].decompress(memo.read_bytes()))
                if not isinstance(record,dict) or record.get('key')!=key or record.get('binding')!=binding:return None
                # A refreshed inventory may change mutable prose on the same SHA.
                if not pages and record.get('updated_at')!=pr.get('updated_at'):return None
                raw=record['raw'].encode();value=_module_context['json'].loads(raw)
                if not pages and isinstance(value,dict) and any(
                        field in pr and value.get(field)!=pr[field] for field in ('title','body','updated_at')):return None
                if pages:
                    if (not isinstance(value,list) or not value or
                        any(not isinstance(chunk,list) or len(chunk)!=100 for chunk in value[:-1]) or
                        not isinstance(value[-1],list) or len(value[-1])>=100):return None
                    value=[row for chunk in value for row in chunk]
                    if any(not isinstance(row,dict) or not isinstance(row.get('filename'),str) for row in value):return None
                elif (not isinstance(value,dict) or value.get('number')!=n or self.merged_binding(value)!=binding):return None
                self.inputs[key]=raw;self.memo[key]=value
                return value
            raw=self.inputs[key]
            record=dict(key=key,binding=binding,updated_at=pr.get('updated_at'),raw=raw.decode())
            memo.parent.mkdir(parents=True,exist_ok=True)
            import fcntl
            from merged_inventory import prune
            # Optional publication shares the inventory's nonblocking exclusion
            # and storage bound; no API observation holds this lock.
            with (memo.parent/'.inventory.lock').open('a') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:return None
                payload=_module_context['gzip'].compress(_module_context['json'].dumps(record).encode())
                if len(payload)>32*1024*1024:return None
                with _module_context['tempfile'].NamedTemporaryFile(dir=memo.parent,delete=False) as tmp:
                    try:
                        tmp.write(payload);tmp.close();_module_context['os'].replace(tmp.name,memo)
                    finally:
                        _module_context['Path'](tmp.name).unlink(missing_ok=True)
                prune(memo.parent,memo)
        except (OSError,ValueError,TypeError,KeyError,AttributeError,EOFError,_module_context['zlib'].error):
            # A memo is optional; corrupt/unreadable records always fall back to gh.
            return None
