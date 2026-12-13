#!/usr/bin/env python3
"""Static iOS17 configuration contracts. No Swift, Flutter, network or device needed."""
from collections import Counter
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[3]
IOS = ROOT / 'app/ios'
SCRIPT = ROOT / 'tooling/ios/build-local-ios17.sh'


def objects():
    text = (IOS / 'Runner.xcodeproj/project.pbxproj').read_text()
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    headers = list(re.finditer(r'(?m)^\t\t([A-F0-9]{24})\s*=\s*\{', text))
    return {h.group(1): text[h.end():headers[i + 1].start()
            if i + 1 < len(headers) else len(text)] for i, h in enumerate(headers)}


def field(body, name):
    match = re.search(r'\b' + re.escape(name) + r'\s*=\s*([^;]+);', body)
    return match.group(1).strip().strip('"') if match else None


def refs(body, name):
    match = re.search(r'\b' + re.escape(name) + r'\s*=\s*\((.*?)\);', body, re.S)
    return re.findall(r'\b[A-F0-9]{24}\b', match.group(1)) if match else []


class IOS17Configuration(unittest.TestCase):
    def test_all_plists_and_entitlements_parse(self):
        files = sorted(set(IOS.rglob('*.plist')) | set(IOS.rglob('*.entitlements')))
        self.assertGreaterEqual(len(files), 11)
        for path in files:
            with self.subTest(path=path.relative_to(IOS)), path.open('rb') as file:
                self.assertIsInstance(plistlib.load(file), dict)

    def test_all_target_and_project_configurations_are_explicit_ios17(self):
        obj = objects()
        configs = {key: body for key, body in obj.items()
                   if field(body, 'isa') == 'XCBuildConfiguration'}
        self.assertEqual(len(configs), 18)
        counts = Counter(field(body, 'IPHONEOS_DEPLOYMENT_TARGET') for body in configs.values())
        self.assertEqual(counts, {'17.0': 18})
        owners = [body for body in obj.values()
                  if field(body, 'isa') in ('PBXNativeTarget', 'PBXProject')]
        self.assertEqual(len(owners), 6)
        used = []
        for owner in owners:
            ids = refs(obj[field(owner, 'buildConfigurationList')], 'buildConfigurations')
            with self.subTest(owner=field(owner, 'name') or 'project'):
                self.assertEqual(len(ids), 3)
                self.assertEqual({field(obj[key], 'name') for key in ids},
                                 {'Debug', 'Release', 'Profile'})
                self.assertTrue(all(key in configs for key in ids))
            used.extend(ids)
        self.assertEqual(Counter(used), {key: 1 for key in configs})

    def test_framework_and_xcconfig_are_synchronized(self):
        with (IOS / 'Flutter/AppFrameworkInfo.plist').open('rb') as file:
            self.assertEqual(plistlib.load(file)['MinimumOSVersion'], '17.0')
        text = (IOS / 'Flutter/IOS17.xcconfig').read_text()
        self.assertRegex(text, r'(?m)^IPHONEOS_DEPLOYMENT_TARGET = 17\.0$')
        self.assertIn('ARCHS[sdk=iphoneos*] = arm64', text)
        self.assertIn('SUPPORTED_PLATFORMS = iphoneos iphonesimulator', text)
        self.assertNotRegex(text, r'(?m)^(?:EXCLUDED_ARCHS|ARCHS)\s*=')
        for name, include in (
            ('Flutter/Debug.xcconfig', '"IOS17.xcconfig"'),
            ('Flutter/Release.xcconfig', '"IOS17.xcconfig"'),
            ('ShareExtension/ShareExtension.xcconfig', '"../Flutter/IOS17.xcconfig"'),
            ('CompanionWidget/CompanionWidget.xcconfig', '"../Flutter/IOS17.xcconfig"'),
        ):
            with self.subTest(config=name):
                data = (IOS / name).read_text()
                self.assertTrue(data.rstrip().endswith('#include ' + include))
                self.assertIn('Generated.xcconfig', data)

    def test_extensions_match_main_app_baseline(self):
        obj = objects()
        targets = {field(body, 'name'): body for body in obj.values()
                   if field(body, 'isa') == 'PBXNativeTarget'}
        for name in ('Runner', 'ShareExtension', 'CompanionWidget', 'RunnerTests', 'PhoneRunnerUITests'):
            self.assertIn(name, targets)
            ids = refs(obj[field(targets[name], 'buildConfigurationList')], 'buildConfigurations')
            self.assertTrue(all(field(obj[key], 'IPHONEOS_DEPLOYMENT_TARGET') == '17.0' for key in ids))

    def test_newer_api_availability_is_not_downgraded(self):
        continued = (IOS / 'Runner/ContinuedRun.swift').read_text()
        self.assertIn('guard #available(iOS 26.0, *),', continued)
        self.assertIn('@available(iOS 26.0, *)', continued)
        self.assertIn('BGContinuedProcessingTaskRequest(', continued)
        self.assertIn('iOS 26 and later', continued)
        contacts = (IOS / 'Runner/IOSSystemTools.swift').read_text()
        self.assertIn('if #available(iOS 18.0, *)', contacts)

    def test_entitlements_have_no_private_jailbreak_escalation(self):
        forbidden = ('platform-application', 'get-task-allow', 'task_for_pid-allow',
                     'com.apple.private.', 'com.apple.system-task-ports',
                     'dynamic-codesigning', 'com.apple.security.cs.allow-jit')
        for path in IOS.rglob('*.entitlements'):
            with path.open('rb') as file:
                values = plistlib.load(file)
            self.assertFalse([key for key in values if any(key.startswith(p) for p in forbidden)])
        with (IOS / 'Runner/Runner.entitlements').open('rb') as f:
            app = plistlib.load(f)
        with (IOS / 'ShareExtension/ShareExtension.entitlements').open('rb') as f:
            share = plistlib.load(f)
        self.assertEqual(app['com.apple.security.application-groups'], share['com.apple.security.application-groups'])

    def test_local_script_is_syntax_valid_and_help_has_no_side_effects(self):
        subprocess.run(['bash', '-n', str(SCRIPT)], check=True)
        help_result = subprocess.run(['bash', str(SCRIPT), '--help'], text=True, capture_output=True)
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn('preflight only', help_result.stdout)
        self.assertIn('unsigned IPA', help_result.stdout)
        text = SCRIPT.read_text()
        self.assertIn('ACTION=check', text)
        self.assertIn('-disableAutomaticPackageResolution -skipPackageUpdates', text)
        self.assertIn('CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO', text)
        self.assertNotIn('-allowProvisioningUpdates', text)
        self.assertIn('Engine/.ready', text)
        self.assertNotRegex(text, r'(?m)^\s*(?:curl|wget|flutter (?:pub|precache)|.*devicectl install)\b')


if __name__ == '__main__':
    unittest.main(verbosity=2)
