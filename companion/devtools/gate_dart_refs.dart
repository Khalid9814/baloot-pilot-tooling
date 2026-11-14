// Use the pinned SDK's existing analyzer, YAML and semver dependencies.
// This helper only reads pubspec and test imports; it never executes test code.
import 'dart:convert';
import 'dart:io';

import 'package:analyzer/dart/analysis/utilities.dart';
import 'package:analyzer/dart/ast/ast.dart';
import 'package:path/path.dart' as p;
import 'package:pub_semver/pub_semver.dart';
import 'package:yaml/yaml.dart';

Future<void> main() async {
  try {
    final input = jsonDecode(await stdin.transform(utf8.decoder).join()) as Map;
    final mobile = input['mobile'] as String;
    final pubspec =
        loadYaml(File(p.join(mobile, 'pubspec.yaml')).readAsStringSync())
            as YamlMap;
    final constraint = pubspec['environment']['sdk'] as String;
    final dartVersion = Version.parse(Platform.version.split(' ').first);
    if (!VersionConstraint.parse(constraint).allows(dartVersion)) {
      throw StateError(
        'Dart SDK $dartVersion does not satisfy pubspec environment.sdk $constraint',
      );
    }
    final packageName = pubspec['name'] as String;
    final imports = <String, List<String>>{};
    for (final test in (input['tests'] as List).cast<String>()) {
      final unit = parseString(
        content: File(test).readAsStringSync(),
        path: test,
      ).unit;
      final targets = <String>{};
      for (final directive in unit.directives.whereType<ImportDirective>()) {
        for (final literal in [
          directive.uri,
          ...directive.configurations.map((c) => c.uri),
        ]) {
          final value = literal.stringValue;
          if (value == null)
            throw StateError('Unsupported Dart import in $test');
          final uri = Uri.parse(value);
          if (uri.scheme == 'package') {
            if (uri.pathSegments.first != packageName) continue;
            targets.add(
              p.normalize(
                p.joinAll([mobile, 'lib', ...uri.pathSegments.skip(1)]),
              ),
            );
          } else if (uri.scheme.isEmpty || uri.scheme == 'file') {
            targets.add(p.normalize(p.fromUri(Uri.file(test).resolveUri(uri))));
          }
        }
      }
      imports[test] = targets.toList()..sort();
    }
    stdout.writeln(jsonEncode(imports));
  } catch (error) {
    stderr.writeln('FAIL_CLOSED: Dart import/SDK validation: $error');
    exitCode = 1;
  }
}
