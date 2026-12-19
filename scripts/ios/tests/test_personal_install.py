"""Exercise the signing/install orchestration without pretending to run Xcode."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'build-rc1-personal.sh'
SHA = 'a' * 40


class PersonalInstallTests(unittest.TestCase):
    def run_build(self, install=False, fail_install=False, dirty=False, inside=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / 'repo'
            script = repo / 'scripts/ios/build-rc1-personal.sh'
            script.parent.mkdir(parents=True)
            script.write_text(SCRIPT.read_text())
            app = repo / 'homeschool-tutor/ios/App/App'
            (app / 'public').mkdir(parents=True)
            (app / 'public/index.html').write_text('<html></html>')
            (app / 'capacitor.config.json').write_text('{"appId":"ai.agnusdei.bede"}')
            bins = root / 'bin'
            bins.mkdir()
            commands = {
                'uname': 'echo Darwin',
                'git': 'if [ "$1" = rev-parse ]; then echo "$TEST_SHA"; '
                       'elif [ "$TEST_DIRTY" = 1 ]; then echo " M file"; fi',
                'node': 'exit 0', 'npm': 'echo npm >> "$TEST_LOG"', 'npx': 'exit 0',
                'codesign': 'echo codesign >> "$TEST_LOG"',
                'xcodebuild': '''
if [ "$1" = -version ]; then echo 'Xcode test double'; exit 0; fi
while [ "$#" -gt 0 ]; do
  if [ "$1" = -derivedDataPath ]; then
    shift
    mkdir -p "$1/Build/Products/Release-iphoneos/App.app"
  fi
  shift
done
echo build >> "$TEST_LOG"
''',
                'xcrun': '''
if [ "$1" = --find ]; then exit 0; fi
echo install >> "$TEST_LOG"
[ "$TEST_FAIL_INSTALL" != 1 ]
''',
            }
            for name, content in commands.items():
                tool = bins / name
                tool.write_text('#!/bin/bash\nset -e\n' + content + '\n')
                tool.chmod(0o755)
            out = repo / 'output' if inside else root / 'output'
            env = dict(os.environ, PATH=f'{bins}:{os.environ["PATH"]}',
                       BEDE_RC1_SOURCE_SHA=SHA, BEDE_APPLE_TEAM_ID='TEST',
                       BEDE_IOS_DEVICE_ID='TEST', BEDE_RC1_OUTPUT_DIR=str(out),
                       TEST_SHA=SHA, TEST_LOG=str(root / 'calls'),
                       TEST_DIRTY=str(int(dirty)), TEST_FAIL_INSTALL=str(int(fail_install)))
            result = subprocess.run(['bash', str(script)] + (['--install'] if install else []),
                                    env=env, capture_output=True, text=True)
            metadata = '\n'.join(p.read_text() for p in out.glob('*/BUILD-METADATA.txt'))
            calls = (root / 'calls').read_text() if (root / 'calls').exists() else ''
            return result, metadata, calls

    def test_build_only_does_not_install(self):
        result, metadata, calls = self.run_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('install', calls)
        self.assertIn('status=HOLD', metadata)

    def test_install_after_signature_verification(self):
        result, metadata, calls = self.run_build(install=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(calls.index('codesign'), calls.index('install'))
        self.assertIn('installation=installed-on-connected-device', metadata)
        self.assertIn('status=HOLD', metadata)

    def test_failed_install_never_reports_success(self):
        result, metadata, _ = self.run_build(install=True, fail_install=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('installation=', metadata)
        self.assertNotIn('Installed engineering candidate.', result.stdout)

    def test_dirty_checkout_rejected_before_build(self):
        result, _, calls = self.run_build(dirty=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, '')

    def test_signing_output_inside_checkout_rejected(self):
        result, _, calls = self.run_build(inside=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, '')


if __name__ == '__main__':
    unittest.main()
