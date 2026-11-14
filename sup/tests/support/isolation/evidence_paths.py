"""EvidenceTests: evidence paths methods; dependencies resolve through the public entry."""


class EvidencePathsMethods:
    def test_escaped_successful_path_cannot_hide_escape(self):
        self.add_trace_line(r'3.100 openat(AT_FDCWD, "x", O_RDONLY) = 3<\x2fhome\x2fagent\x2foutside>')
        self.reseal()
        with self.assertRaisesRegex(ValueError,'escaped'):self._test_api.verify(self.root)

    def test_relative_dirfd_failure_logged_without_host_resolution(self):
        self.add_trace_line('3.100 openat(4</outside>, "decoy.md", O_RDONLY) = -1 ENOENT (No such file)')
        events,complete=self._test_api.access_events(self.root,self.config,'prove')
        row=next(e for e in events if e['time']=='3.100')
        self.assertEqual(row['path'],'/outside/decoy.md');self.assertTrue(row['would_deny'])
        self.assertFalse(row['opened']);self.assertTrue(complete)

    def test_review_pipe_reopen_is_an_inherited_object(self):
        self.add_trace_line(self.PIPE_REOPEN)
        events, complete = self._test_api.access_events(self.root, self.config, 'prove')
        row = next(e for e in events if e['raw'] == self.PIPE_REOPEN)
        self.assertTrue(complete)
        self.assertTrue(row['opened'])
        self.assertEqual(row['inherited_object'], 'pipe:[2087110197]')
        self.assertIsNone(row['path'])
        self.assertFalse(row['would_deny'])
        self.reseal(); self._test_api.verify(self.root)

    def test_fd_reopen_accepts_only_known_inherited_objects(self):
        original = self.trace.read_text()
        for path in ('/dev/fd/63', '/proc/self/fd/63'):
            for obj in ('pipe:[2087110197]', 'socket:[2087110197]', 'anon_inode:[eventpoll]'):
                with self.subTest(path=path, obj=obj):
                    self.trace.write_text(original)
                    self.add_trace_line(self.PIPE_REOPEN.replace('/dev/fd/63', path).replace('pipe:[2087110197]', obj))
                    self.reseal(); self._test_api.verify(self.root)

    def test_fd_reopen_to_outside_file_still_refuses(self):
        original = self.trace.read_text()
        for path in ('/dev/fd/63', '/proc/self/fd/63'):
            with self.subTest(path=path):
                self.trace.write_text(original)
                line = self.PIPE_REOPEN.replace('/dev/fd/63', path).replace('pipe:[2087110197]', '/outside/decoy')
                self.add_trace_line(line)
                events, complete = self._test_api.access_events(self.root, self.config, 'prove')
                row = next(e for e in events if e['raw'] == line)
                self.assertTrue(complete)
                self.assertEqual(row['path'], '/outside/decoy')
                self.assertTrue(row['opened'] and row['would_deny'])
                self.reseal()
                with self.assertRaisesRegex(ValueError, 'escaped'): self._test_api.verify(self.root)

    def test_nonpath_open_annotation_never_gets_general_exemption(self):
        original = self.trace.read_text()
        for path, obj in (('/tmp/x', 'pipe:[2087110197]'),
                          ('/dev/fd/not-a-number', 'pipe:[2087110197]'),
                          ('/proc/self/fd/63/extra', 'socket:[2087110197]'),
                          ('/dev/fd/63', 'pipe:[not-an-inode]'),
                          ('/dev/fd/63', 'unknown:[2087110197]')):
            with self.subTest(path=path, obj=obj):
                self.trace.write_text(original)
                self.add_trace_line(self.PIPE_REOPEN.replace('/dev/fd/63', path).replace('pipe:[2087110197]', obj))
                self.reseal()
                with self.assertRaises(ValueError): self._test_api.verify(self.root)

    def test_ambiguous_success_and_unfinished_forms_never_certify(self):
        original=self.trace.read_text()
        for line in ['3.100 openat(AT_FDCWD, "x", O_RDONLY) = 3',
                     '3.100 openat(AT_FDCWD, "x", O_RDONLY <unfinished ...>',
                     '3.100 <... openat resumed> ) = 3</outside/decoy>',
                     '3.100 openat(AT_FDCWD, 0xbad, O_RDONLY) = ???']:
            self.trace.write_text(original);self.add_trace_line(line);self.reseal()
            with self.subTest(line=line),self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_review_terminal_unknown_syscall_at_clean_exit_verifies(self):
        child = self.root / 'trace.124'
        child.write_text(self.EXITING_THREAD)
        self.assertTrue(self._test_api.trace_complete(child))
        self.reseal(); self._test_api.verify(self.root)

    def test_terminal_unknown_syscall_exception_is_exact(self):
        child = self.root / 'trace.124'
        cases = [self.EXITING_THREAD[:-1],
                 self.EXITING_THREAD.splitlines()[0] + '\n',
                 self.EXITING_THREAD.replace('exited with 0', 'exited with 1'),
                 self.EXITING_THREAD.replace('exited with 0', 'killed by SIGKILL'),
                 self.EXITING_THREAD + '1794395148.341000 +++ exited with 0 +++\n',
                 self.EXITING_THREAD.replace('???(', '???(0,'),
                 self.EXITING_THREAD.replace('1794395148.340800 ', ''),
                 self.EXITING_THREAD.replace('1794395148.340986 ', ''),
                 self.EXITING_THREAD.replace('<unfinished ...>', '<unfinished ...> extra'),
                 self.EXITING_THREAD.replace('\n1794395148.340986', '\n\n1794395148.340986'),
                 '1794395148.340700 ???\n' + self.EXITING_THREAD,
                 '1794395148.340700 <... openat resumed> ) = 3</outside>\n' + self.EXITING_THREAD,
                 'strace: detached\n' + self.EXITING_THREAD]
        for data in cases:
            with self.subTest(data=data):
                child.write_text(data)
                self.assertFalse(self._test_api.trace_complete(child))
                self.reseal()
                with self.assertRaises(ValueError): self._test_api.verify(self.root)

    def test_unfinished_open_and_connect_remain_incomplete_attempts(self):
        child = self.root / 'trace.124'
        for line, syscall in [
                ('1794395148.340700 openat(AT_FDCWD</task>, "/outside/decoy", O_RDONLY <unfinished ...>', 'openat'),
                ('1794395148.340700 connect(3<socket:[123]>, {sa_family=AF_INET, sin_port=htons(443), sin_addr=inet_addr("8.8.8.8")}, 16 <unfinished ...>', 'connect')]:
            with self.subTest(syscall=syscall):
                child.write_text(line + '\n' + self.EXITING_THREAD)
                events, complete = self._test_api.access_events(self.root, self.config, 'prove')
                self.assertFalse(complete)
                row = next(e for e in events if e['raw'] == line)
                self.assertEqual(row['syscall'], syscall)
                self.assertTrue(row['would_deny'])
                self.assertFalse(row.get('opened', row.get('connected')))
                if syscall == 'openat': self.assertEqual(row['path'], '/outside/decoy')
                self.reseal()
                with self.assertRaises(ValueError): self._test_api.verify(self.root)
