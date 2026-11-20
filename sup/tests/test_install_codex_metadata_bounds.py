"""Exercise the extracted package manifest byte limit through the CLI."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    'install_codex_metadata_bounds', ROOT/'sup/ci/install_codex.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class RegistryResponse(io.BytesIO):
    status = 200

    def __init__(self, body, url):
        super().__init__(body)
        self.url = url

    def geturl(self):
        return self.url


class FixtureRegistry:
    def __init__(self, objects):
        self.objects = objects

    def open(self, url, timeout):
        return RegistryResponse(self.objects[url], url)


def package_archive(name, version, manifest):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as package:
        for path, content in (("package/package.json", manifest),
                              ("package/index.js", b'// fixture\n')):
            member = tarfile.TarInfo(path)
            member.size = len(content)
            package.addfile(member, io.BytesIO(content))
    return output.getvalue()


def padded_manifest(name, version, size):
    content = json.dumps({'name': name, 'version': version}, separators=(',', ':')).encode()
    if len(content) > size:
        raise AssertionError('identity object exceeds requested fixture size')
    return content + b' ' * (size - len(content))


class PackageMetadataBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='codex-metadata-bounds-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.pins = installer.read_pins(ROOT/'sup/ci/codex-pins.json')

    def invoke(self, label, manifest_override=None):
        root = self.base/label
        root.mkdir()
        objects = {}
        for pin in self.pins:
            manifest = json.dumps({'name': pin['name'], 'version': pin['version']}).encode()
            if manifest_override and pin['target'] == manifest_override[0]:
                manifest = manifest_override[1]
            archive = package_archive(pin['name'], pin['version'], manifest)
            pin['dist']['integrity'] = 'sha512-' + base64.b64encode(
                hashlib.sha512(archive).digest()).decode()
            objects[pin['metadata_url']] = json.dumps(pin).encode()
            objects[pin['dist']['tarball']] = archive
        registry = FixtureRegistry(objects)
        with mock.patch.object(installer, 'read_pins', return_value=self.pins), \
                mock.patch.object(installer.urllib.request, 'build_opener', return_value=registry), \
                mock.patch.object(installer.sys, 'argv', ['install_codex.py', '--root', str(root)]), \
                mock.patch.object(installer.sys, 'stderr', new_callable=io.StringIO) as stderr:
            result = installer.main()
        return result, stderr.getvalue(), root

    def test_each_package_rejects_oversized_valid_manifest(self):
        for target, name, version in (
                ('launcher', '@openai/codex', installer.VERSION),
                ('linux-x64', '@openai/codex', installer.VERSION + '-linux-x64')):
            with self.subTest(target=target):
                manifest = padded_manifest(name, version, 65_537)
                result, error, root = self.invoke('oversized-' + target, (target, manifest))
                self.assertEqual(result, 1)
                self.assertIn('extracted package.json exceeds 65536 bytes', error)
                self.assertFalse((root/'npm/lib/node_modules/@openai/codex').exists())

    def test_metadata_cap_accepts_exact_limit_and_rejects_one_byte_over(self):
        exact = padded_manifest('@openai/codex', installer.VERSION, 65_536)
        result, error, root = self.invoke('exact-cap', ('launcher', exact))
        self.assertEqual((result, error), (0, ''))
        self.assertTrue((root/'npm/lib/node_modules/@openai/codex').is_dir())

        over = padded_manifest('@openai/codex', installer.VERSION, 65_537)
        result, error, root = self.invoke('over-cap', ('launcher', over))
        self.assertEqual(result, 1)
        self.assertIn('extracted package.json exceeds 65536 bytes', error)
        self.assertFalse((root/'npm/lib/node_modules/@openai/codex').exists())


if __name__ == '__main__':
    unittest.main()
