import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('index',Path(__file__).parents[1]/'tooling-index.py')
INDEX=importlib.util.module_from_spec(spec);spec.loader.exec_module(INDEX)
class ToolingIndexTests(unittest.TestCase):
    def test_prose_and_patterns_are_sources(self):
        for data in ['token password BEGIN sk- ghp_', 'def token(): pass', INDEX.Path(INDEX.__file__).read_text()]:
            self.assertIsNone(INDEX.secret_reason(data.encode()))
    def test_real_formats_refuse(self):
        for value in ['ghp_'+'a'*36, 'github_pat_'+'a'*82, 'sk-proj-'+'a'*60,
                      'AKIA'+'A'*16, '-----BEGIN '+'OPENSSH PRIVATE KEY-----',
                      'eyJ'+'a'*12+'.'+'b'*20+'.'+'c'*32]:
            self.assertIsNotNone(INDEX.secret_reason(value.encode()))
    def test_invalid_encoding_refuses(self):
        with self.assertRaises(UnicodeError): INDEX.secret_reason(bytes([255]))
