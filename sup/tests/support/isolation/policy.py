"""PolicyTests: policy methods; dependencies resolve through the public entry."""


class PolicyMethods:
    def test_exact_hosts_only(self):
        for value in ['evil.github.com:443', 'github.com.evil.test:443',
                      'github.com:80', '127.0.0.1:443', 'github.com:443@evil.test',
                      'github.com.:443', 'GITHUB.COM:0443', '[::1]:443']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self._test_api.authority(value, self._test_api.TASK_HOSTS)
        self.assertEqual(self._test_api.authority('GITHUB.COM:443', self._test_api.TASK_HOSTS), 'github.com')

    def test_position_cannot_reach_github(self):
        with self.assertRaises(ValueError):
            self._test_api.authority('api.github.com:443', self._test_api.POSITION_HOSTS)
        self.assertEqual(self._test_api.authority('pub.dev:443', self._test_api.POSITION_HOSTS), 'pub.dev')

    def test_private_dns_denied(self):
        for address in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '::1', '192.168.1.1'):
            with self._test_api.patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', (address, 443))]):
                with self.subTest(address=address), self.assertRaises(ValueError):
                    self._test_api.public_addresses('github.com')

    def test_mixed_dns_denied(self):
        with self._test_api.patch('socket.getaddrinfo', return_value=[(2,1,6,'',('8.8.8.8',443)),
                                                       (2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):
                self._test_api.public_addresses('github.com')

    def test_mount_and_environment_boundary(self):
        config = self._test_api.fixture_config(self._test_api.Path('/fixture'))
        cmd = self._test_api.sandbox(config, '/transport/socket', '/transport/result', ['-'])
        self.assertEqual(cmd[1:1+len(self._test_api.BWRAP_FLAGS)], list(self._test_api.BWRAP_FLAGS))
        self.assertIn('--unshare-user', self._test_api.BWRAP_FLAGS)
        self.assertIn('--disable-userns', self._test_api.BWRAP_FLAGS)
        self.assertIn('--clearenv', cmd)
        self.assertNotIn('--share-net', cmd)
        binds = [cmd[i+1:i+3] for i,x in enumerate(cmd) if x in ('--bind','--ro-bind')]
        self.assertNotIn(['/','/'], binds)
        self.assertNotIn(['/home/agent','/home/agent'], binds)
        for login in config['login']:
            i = cmd.index(login)
            self.assertEqual(cmd[i-1], '--ro-bind')
            self.assertEqual(cmd[i+1],config['codex_home']+'/'+self._test_api.Path(login).name)
        self.assertFalse(self._test_api.visible('/home/agent/.ssh/id_ed25519', config))
        self.assertFalse(self._test_api.visible('/home/agent/Downloads/candidate.md', config))
        self.assertFalse(self._test_api.visible('/fixture/task_neighbor/candidate.md', config))
        self.assertTrue(self._test_api.visible('/fixture/task/inputs.md', config))
        self.assertTrue(self._test_api.visible('/cache/npm/package', config))

    def test_private_mounts_and_exact_skeleton(self):
        config=self._test_api.fixture_config(self._test_api.Path('/home/agent/work/isolated'))
        self.assertIn('/home/agent/work',config['skeleton_dirs'])
        self.assertTrue(self._test_api.visible('/home/agent/work',config))
        self.assertTrue(self._test_api.visible(config['codex_home']+'/models_cache.json',config))
        self.assertFalse(self._test_api.visible('/home/agent/.codex/models_cache.json',config))
        self.assertFalse(self._test_api.visible('/home/agent/.codex/auth.json',config))
        self.assertFalse(self._test_api.visible('/home/agent/work/decoy.md',config))
        cmd=self._test_api.sandbox(config,'/socket','/result',[])
        self.assertIn(config['codex_home'],cmd)
        self.assertTrue(any(m['kind']=='tmpfs' and m['target']=='/run' for m in config['mounts']))
        config['skeleton_dirs'].append('/outside')
        with self.assertRaises(ValueError):self._test_api.sandbox(config,'/socket','/result',[])

    def test_marker_binds_regular_transport_file(self):
        cmd=self._test_api.sandbox(self._test_api.fixture_config(self._test_api.Path('/fixture')), '/transport/socket', '/transport/result', [])
        i=cmd.index('/run/iso-agent-start')
        self.assertEqual(cmd[i-2:i], ['--ro-bind','/transport/empty-start-marker'])

    def test_preflight_uses_production_namespace_flags(self):
        with self._test_api.tempfile.TemporaryDirectory() as tmp, self._test_api.patch('subprocess.run') as run:
            run.return_value.returncode = 0
            run.return_value.stderr = b''
            self._test_api.isolate.preflight(self._test_api.Path(tmp))
            flags = run.call_args_list[-1].args[0]
            self.assertEqual(flags[1:1+len(self._test_api.BWRAP_FLAGS)], list(self._test_api.BWRAP_FLAGS))

    def test_inner_sandbox_disabled_only_by_outer_launcher(self):
        for flag in ('-s', '--sandbox'):
            original=['-m','model',flag,'read-only','-']
            args, requested=self._test_api.outer_arguments(original)
            self.assertEqual(original,['-m','model',flag,'read-only','-'])
            self.assertEqual(requested,'read-only')
            self.assertEqual(args,['-m','model','-','-s','danger-full-access'])
            cmd=self._test_api.sandbox(self._test_api.fixture_config(self._test_api.Path('/fixture')),'/socket','/result',original)
            self.assertEqual(cmd[-2:],['-s','danger-full-access'])
            self.assertNotIn('read-only',cmd)
            self.assertIn('--json',cmd)

    def test_dependency_aliases_readonly(self):
        config = self._test_api.fixture_config(self._test_api.Path('/fixture'))
        config['dependency_trees'] = ['/fixture/task/node_modules']
        config.update(self._test_api.surface(config))
        cmd = self._test_api.sandbox(config, '/socket', '/result', [])
        i = cmd.index('/fixture/task/node_modules')
        self.assertEqual(cmd[i-1], '--ro-bind')

    def test_old_grants_not_forwarded(self):
        cwd, out, args = self._test_api.isolate.command_options(['codex','exec','--add-dir','/home/agent',
            '-c','mcp_servers.bad.command="gh"','-c','model_reasoning_effort=medium',
            '-C','/task','-o','/answer','--skip-git-repo-check','-'])
        self.assertEqual((cwd,out),('/task','/answer'))
        self.assertNotIn('/home/agent',args)
        self.assertFalse(any('mcp_servers' in v for v in args))
        self.assertIn('model_reasoning_effort=medium',args)

    def test_position_rejects_inline_prompt(self):
        with self.assertRaises(ValueError):
            self._test_api.isolate.command_options(['codex','exec','-C','/task','candidate contents'],position=True)

    def test_position_mount_is_readonly(self):
        config=self._test_api.fixture_config(self._test_api.Path('/fixture'));config['profile']='position';config.update(self._test_api.surface(config))
        cmd=self._test_api.sandbox(config,'/socket','/result',['-'])
        i=cmd.index(config['cwd']);self.assertEqual(cmd[i-1],'--ro-bind')

    def test_unknown_option_fails_closed(self):
        with self.assertRaises(ValueError):
            self._test_api.isolate.command_options(['codex','exec','--remote','unix:///host','-C','/task'])
