#!/usr/bin/env python3
"""Static coverage gate regression: never mistake platform-only patches for full migration."""
import hashlib, importlib.util, json, pathlib, shutil, sys, tempfile, unittest
from unittest import mock
P=pathlib.Path(__file__).with_name('validate_ios_migration.py')
spec=importlib.util.spec_from_file_location('migration_gate_tests',P)
M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
REPO=P.resolve().parents[3]
class MigrationGate(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.repo=pathlib.Path(self.tmp.name);self.directory=self.repo/'runtime/patches';self.directory.mkdir(parents=True)
  lib=self.repo/'runtime/lib';lib.mkdir();shutil.copyfile(REPO/'runtime/lib/rtbuild.py',lib/'rtbuild.py')
  self.name='common.diff';self.sha='a'*64
  (self.directory/self.name).write_text('--- a/x\n+++ b/x\n@@ -1 +1 @@\n-before\n+after\n')
  (self.directory/'series').write_text(self.name+'\n')
  self.requirements={'schema':1,'patches':{self.name:self.sha}}
  self.entry={'baselineSha256':self.sha,'status':'applied','mappedPatches':[self.name],'reason':'Reviewed fixture'}
  self.coverage={'schema':1,'dshVersion':'v','patches':{self.name:self.entry}}
  self.pins={'schema':2,'targetSets':{'android':[],'ohos':[],'ios':[self.name]},'patches':{self.name:{'v':{'x':{'before':'b'*64,'after':'c'*64}}}}}
  self.write()
 def write(self):
  for n,data in [('ios-common-requirements.json',self.requirements),('ios-common-coverage.json',self.coverage),('pins.json',self.pins)]:
   (self.directory/n).write_text(json.dumps(data))
 def valid(self):return M.validate_ios_migration(self.repo,'v')
 def test_valid(self):self.assertEqual(self.valid()['baselineCommonPatches'],1)
 def test_platform_only_rejected(self):
  self.coverage['patches']={};self.write()
  with self.assertRaisesRegex(ValueError,'coverage incomplete'):self.valid()
 def test_unreviewed(self):
  self.entry['status']='pending';self.write()
  with self.assertRaisesRegex(ValueError,'Unreviewed'):self.valid()
 def test_baseline_drift(self):
  self.entry['baselineSha256']='d'*64;self.write()
  with self.assertRaisesRegex(ValueError,'baseline/review'):self.valid()
 def test_maps_unselected(self):
  self.entry['mappedPatches']=['missing.diff'];self.write()
  with self.assertRaisesRegex(ValueError,'unselected'):self.valid()
 def test_missing_pin(self):
  self.pins['patches'][self.name]={};self.write()
  with self.assertRaisesRegex(ValueError,'exact version pins'):self.valid()
 def test_broken_chain(self):
  other='next.diff';(self.directory/other).write_text((self.directory/self.name).read_text());(self.directory/'series').write_text(self.name+'\n'+other+'\n')
  self.pins['targetSets']['ios'].append(other);self.pins['patches'][other]={'v':{'x':{'before':'d'*64,'after':'e'*64}}};self.write()
  with self.assertRaisesRegex(ValueError,'Broken.*hash chain'):self.valid()
 def absorb(self):
  path=self.repo/'evidence.md';path.write_text('Reviewed upstream source and test fixture.\n')
  self.entry.update(status='absorbed-upstream',evidence={'path':'evidence.md','sha256':hashlib.sha256(path.read_bytes()).hexdigest()});self.write()
 def test_absorbed_requires_bound_evidence(self):
  self.absorb();self.assertEqual(self.valid()['baselineCommonPatches'],1)
 def test_evidence_drift(self):
  self.absorb();(self.repo/'evidence.md').write_text('changed')
  with self.assertRaisesRegex(ValueError,'evidence missing or changed'):self.valid()
 def test_evidence_traversal(self):
  self.absorb();self.entry['evidence']['path']='../outside.md';self.write()
  with self.assertRaisesRegex(ValueError,'Unsafe'):self.valid()
 def test_real_incomplete_blocks_before_npm_and_output(self):
  path=P.with_name('prepare-inputs.py');s=importlib.util.spec_from_file_location('prepare_migration_tests',path);p=importlib.util.module_from_spec(s);s.loader.exec_module(p)
  output=pathlib.Path(self.tmp.name)/'not-created'
  argv=[str(path),'--target','ios','--node','/missing/node','--npm','/missing/npm','--cache',str(output.parent/'cache'),'--out',str(output)]
  self.coverage['patches']={};self.write()
  # Run an isolated copy so this regression stays valid after production coverage is completed.
  fake=self.repo/'runtime/mobile/package';fake.mkdir(parents=True,exist_ok=True)
  shutil.copyfile(path,fake/'prepare-inputs.py');shutil.copyfile(P,fake/P.name)
  (fake/'composition.json').write_text(json.dumps({'dshVersion':'v'}))
  s=importlib.util.spec_from_file_location('prepare_migration_fixture',fake/'prepare-inputs.py');p=importlib.util.module_from_spec(s);s.loader.exec_module(p)
  with mock.patch.object(sys,'argv',argv),mock.patch.object(p,'validate_dsh_lock'),mock.patch.object(p.subprocess,'run') as run:
   with self.assertRaisesRegex(ValueError,'coverage incomplete'):p.main()
   run.assert_not_called();self.assertFalse(output.exists())
if __name__=='__main__':unittest.main()
