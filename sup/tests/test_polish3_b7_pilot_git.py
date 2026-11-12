"""G142: qualify the shell adapter and its sibling candidate independently."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SUP = Path(__file__).resolve().parents[1]


class CandidateShellAdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="polish3-b7-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Exercise the quoting used to bind a literal path into function bodies.
        self.candidate = self.root / "candidate ' $(touch INJECTED) ;" / "sup"
        self.candidate.mkdir(parents=True)
        self.adapter = self.candidate / "pilot-git.sh"
        self.adapter.write_text((SUP / "pilot-git.sh").read_text())
        self.implementation = self.candidate / "pilot_git.py"
        self.implementation.write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            "print(json.dumps([str(Path(__file__).resolve()), sys.argv[1:]]))\n"
        )
        self.away = self.root / "other working directory"
        self.away.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("GIT_", "BASH_FUNC_"))
                    and k not in ("BASH_ENV", "ENV", "PYTHONPATH", "PYTHONHOME")}
        self.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                        CDPATH=str(self.root), HOME=str(self.root))

    def launch(self, command="git", args=("--version",), tail=""):
        return subprocess.run(
            ["bash", "--noprofile", "--norc", "-c",
             'set -euo pipefail; original_path=$PATH; source "$1"; '
             'test "$PATH" = "$original_path"; cd -- "$2"; '
             'shift 2; "$@"' + tail,
             "fixture", str(self.adapter.relative_to(self.root)),
             str(self.away), command, *args],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=15,
        )

    def qualify(self, command="git", args=("--version",)):
        result = self.launch(command, args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip(), "adapter did not run the candidate")
        expected_args = (["--gh"] if command == "gh" else []) + list(args)
        self.assertEqual(json.loads(result.stdout),
                         [str(self.implementation), expected_args])

    def test_source_binds_candidate_after_chdir_and_preserves_argv(self):
        for command in ("git", "gh"):
            with self.subTest(command=command):
                self.qualify(command, ("--version", "two words", "", "$(touch ARG_INJECTED)"))
        self.assertFalse((self.root / "INJECTED").exists())
        self.assertFalse((self.away / "INJECTED").exists())
        self.assertFalse((self.away / "ARG_INJECTED").exists())

    def test_candidate_implementation_mutation_reaches_both_adapters(self):
        self.implementation.write_text("raise SystemExit(79)\n")
        for command in ("git", "gh"):
            with self.subTest(command=command):
                result = self.launch(command)
                self.assertEqual(result.returncode, 79, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_missing_candidate_never_falls_back_to_installed_bytes(self):
        self.implementation.unlink()
        for command in ("git", "gh"):
            with self.subTest(command=command):
                result = self.launch(command)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(str(self.implementation), result.stderr)
                self.assertEqual(result.stdout, "")

    def test_qualification_detects_independent_adapter_mutations(self):
        # A bypass adapter and a stale-generation adapter must both fail the
        # same behavioral qualification that accepts the unchanged adapter.
        self.qualify()
        stale = self.root / "stale.py"
        stale.write_text('print("STALE GENERATION")\n')
        for body in (
            "git() { return 0; }; gh() { return 0; }\n",
            'git() { python3 "$HOME/stale.py" "$@"; }; '
            'gh() { python3 "$HOME/stale.py" --gh "$@"; }\n',
        ):
            self.adapter.write_text(body)
            for command in ("git", "gh"):
                with self.subTest(body=body, command=command):
                    with self.assertRaises((AssertionError, ValueError)):
                        self.qualify(command)

    def test_adapter_keeps_functions_and_path_in_host_shell(self):
        self.qualify()
        result = self.launch(tail=(
            '; bash --noprofile --norc -c '
            "'! declare -F git && ! declare -F gh'; "
            'if env | /usr/bin/grep -q "^BASH_FUNC_\\(git\\|gh\\)"; '
            'then exit 91; fi'
        ))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_actual_candidate_boundary_accepts_version_and_refuses_hostile_config(self):
        # Real candidate bytes and helper, without patching the adapter's text.
        for name in ("pilot_git.py", "git_worktree_guard.py"):
            (self.candidate / name).write_text((SUP / name).read_text())
        accepted = self.launch()
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertIn("git version", accepted.stdout)
        subprocess.run(["/usr/bin/git", "init", "-q", str(self.away)],
                       env=self.env, check=True, capture_output=True, timeout=15)
        subprocess.run(["/usr/bin/git", "-C", str(self.away), "config",
                        "alias.planted", "!touch HOST-EXECUTED"],
                       env=self.env, check=True, capture_output=True, timeout=15)
        refused = self.launch(args=("status", "--porcelain"))
        self.assertEqual(refused.returncode, 125, refused.stderr)
        self.assertIn("outside pilot allowlist: alias.planted", refused.stderr)
        self.assertFalse((self.away / "HOST-EXECUTED").exists())


if __name__ == "__main__":
    unittest.main()
