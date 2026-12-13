"""Offline selection tests for explicit iOS patch isolation; no engine code runs."""
import json
from pathlib import Path
import tempfile
import unittest
import rtbuild


class IOSSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.root.joinpath('series').write_text('common.diff\nmobile.diff\nios.diff\n')
        for name in ('common.diff', 'mobile.diff', 'ios.diff'):
            self.root.joinpath(name).write_text('--- a/x\n+++ b/x\n@@ -1 +1 @@\n-before\n+after\n')
        self.pins = {'schema': 2, 'patches': {}, 'targetSets': {
            'android': ['common.diff'], 'ohos': ['common.diff', 'mobile.diff'],
            'ios': ['common.diff', 'ios.diff']}}

    def test_ios_is_explicit_and_keeps_series_order(self):
        self.pins['targetSets']['ios'].reverse()
        selected, _ = rtbuild.select_dsh_patches(self.pins, str(self.root), 'ios')
        self.assertEqual(selected, ['common.diff', 'ios.diff'])

    def test_android_does_not_receive_ios_overlay(self):
        selected, _ = rtbuild.select_dsh_patches(self.pins, str(self.root), 'android')
        self.assertEqual(selected, ['common.diff'])

    def test_missing_ios_has_no_ohos_fallback(self):
        del self.pins['targetSets']['ios']
        self.pins['targetSets']['ohos'].append('ios.diff')
        with self.assertRaisesRegex(SystemExit, 'no patches configured for target ios'):
            rtbuild.select_dsh_patches(self.pins, str(self.root), 'ios')

    def test_duplicate_ios_registration_is_rejected(self):
        self.pins['targetSets']['ios'].append('ios.diff')
        with self.assertRaisesRegex(SystemExit, 'duplicate patch'):
            rtbuild.select_dsh_patches(self.pins, str(self.root), 'ios')


if __name__ == '__main__':
    unittest.main()
