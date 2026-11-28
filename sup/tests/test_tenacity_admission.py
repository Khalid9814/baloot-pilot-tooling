"""Tenacity admission stays aligned with hosted runtime provisioning."""
import ast
import importlib.util
import re
import shlex
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
ADMISSION_PATH = ROOT / 'sup' / 'engine' / 'tooling_admission.py'
QUALIFICATION_PATH = ROOT / 'sup' / 'ci' / 'qualify_python.sh'
MODULE_SPEC = importlib.util.spec_from_file_location('tooling_admission', ADMISSION_PATH)
tooling_admission = importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(tooling_admission)


def bootstrap_libraries_from_source(source):
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == 'BOOTSTRAP_LIBRARIES':
                    return ast.literal_eval(node.value)
    raise AssertionError('tooling_admission.py has no literal BOOTSTRAP_LIBRARIES mapping')


def provisioning_install_tokens(script):
    lines = script.splitlines()
    start = next(
        index for index, line in enumerate(lines)
        if '"$runtime" -I -m pip install' in line
    )
    command = []
    for line in lines[start:]:
        stripped = line.rstrip()
        command.append(stripped.removesuffix('\\'))
        if not stripped.endswith('\\'):
            break
    return shlex.split(' '.join(command))


def import_probe_modules(script):
    line = next(line for line in script.splitlines() if 'env -i PATH=' in line and " -c '" in line)
    command = shlex.split(line)
    code = command[command.index('-c') + 1]
    tree = ast.parse(code)
    imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
    return imports


class TenacityAdmission(unittest.TestCase):
    def test_tenacity_admission_matches_qualification_provisioning(self):
        admission_source = ADMISSION_PATH.read_text(encoding='utf-8')
        script = QUALIFICATION_PATH.read_text(encoding='utf-8')
        source_bootstrap = bootstrap_libraries_from_source(admission_source)
        self.assertEqual(
            source_bootstrap.get('tenacity'),
            '9.2.1',
            'tooling_admission.py must bootstrap tenacity version 9.2.1',
        )
        self.assertEqual(
            tooling_admission.BOOTSTRAP_LIBRARIES['tenacity'],
            '9.2.1',
            'BOOTSTRAP_LIBRARIES must admit tenacity version 9.2.1',
        )
        registry = ROOT / 'sup' / 'ci' / 'admitted-libraries.json'
        self.assertFalse(
            registry.exists(),
            'admitted-libraries.json appeared on the implementation base; re-spec is required',
        )
        effective = tooling_admission.admitted_libraries()
        self.assertEqual(
            effective,
            tooling_admission.BOOTSTRAP_LIBRARIES,
            'admitted_libraries() must use the bootstrap registry when JSON is absent',
        )
        self.assertEqual(
            effective.get('tenacity'),
            '9.2.1',
            'effective admission must contain tenacity version 9.2.1',
        )

        tokens = provisioning_install_tokens(script)
        tenacity_tokens = [token for token in tokens if re.fullmatch(r'(?i)tenacity(?:.*)', token)]
        self.assertEqual(
            tenacity_tokens,
            ['tenacity==9.2.1'],
            'pip install must contain exactly one tenacity==9.2.1 token',
        )
        pin_tokens = re.findall(r'(?i)(?<![\w.-])tenacity(?:==|!=|<=|>=|~=|<|>)[^\s\\]+', script)
        self.assertEqual(
            pin_tokens,
            ['tenacity==9.2.1'],
            'qualification script must contain only the tenacity==9.2.1 version pin',
        )
        imports = import_probe_modules(script)
        self.assertEqual(
            imports.count('tenacity'),
            1,
            'isolated runtime import probe must include tenacity exactly once',
        )


if __name__ == '__main__':
    unittest.main()
