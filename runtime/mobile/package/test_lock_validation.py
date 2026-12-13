#!/usr/bin/env python3
"""Offline regression tests: false rc.5 locks must fail before npm runs."""
import base64, copy, hashlib, importlib.util, json, pathlib, sys, tempfile, unittest
from unittest import mock
P=pathlib.Path(__file__).with_name('prepare-inputs.py')
spec=importlib.util.spec_from_file_location('prepare_inputs_lock_tests',P)
M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
VERSION='0.2.2-rc.5';SRI='sha512-'+base64.b64encode(b'\0'*64).decode()
def pkg(name):
 return {'version':VERSION,'resolved':f'https://registry.npmjs.org/{name}/-/{name.split("/")[-1]}-{VERSION}.tgz','integrity':SRI}
class LockValidation(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.repo=pathlib.Path(self.tmp.name);self.source=self.repo/'runtime/locks'/('dsh-'+VERSION);self.source.mkdir(parents=True)
  self.package={'private':True,'dependencies':{'@deepseek-ai/dsh':VERSION}}
  root=pkg('@deepseek-ai/dsh');root['dependencies']={'@deepseek-ai/dsh-app-boot':VERSION}
  self.lock={'lockfileVersion':3,'packages':{'':{'dependencies':self.package['dependencies']},'node_modules/@deepseek-ai/dsh':root,'node_modules/@deepseek-ai/dsh-app-boot':pkg('@deepseek-ai/dsh-app-boot')}}
  self.metadata={'version':VERSION,'dist':{'tarball':root['resolved'],'integrity':SRI},'dependencies':root['dependencies']}
  (self.source/'package.json').write_text(json.dumps(self.package));(self.source/'upstream-metadata.json').write_text(json.dumps(self.metadata))
  self.config={'dshVersion':VERSION};self.write()
 def write(self):
  raw=(json.dumps(self.lock,indent=2)+'\n').encode();(self.source/'package-lock.json').write_bytes(raw);self.config['dshLockSha256']=hashlib.sha256(raw).hexdigest()
 def valid(self):return M.validate_dsh_lock(self.repo,self.config)
 def test_valid_real_format(self):self.assertEqual(self.valid(),self.config['dshLockSha256'])
 def test_null_hash(self):
  self.config['dshLockSha256']=None
  with self.assertRaisesRegex(ValueError,'SHA-256'):self.valid()
 def test_hash_drift(self):
  with (self.source/'package-lock.json').open('a') as f:f.write(' ')
  with self.assertRaisesRegex(ValueError,'SHA-256'):self.valid()
 def test_root_renamed_rc1_tarball_even_with_updated_hash(self):
  p=self.lock['packages']['node_modules/@deepseek-ai/dsh'];p['resolved']=p['resolved'].replace('rc.5','rc.1');self.write()
  with self.assertRaisesRegex(ValueError,'authentic upstream'):self.valid()
 def test_transitive_renamed_rc1_tarball_even_with_updated_hash(self):
  p=self.lock['packages']['node_modules/@deepseek-ai/dsh-app-boot'];p['resolved']=p['resolved'].replace('rc.5','rc.1');self.write()
  with self.assertRaisesRegex(ValueError,'version/tarball'):self.valid()
 def test_missing_real_dependency_edges(self):
  self.lock['packages']['node_modules/@deepseek-ai/dsh']['dependencies']={};self.write()
  with self.assertRaisesRegex(ValueError,'dependency edges'):self.valid()
 def test_package_root_drift(self):
  self.lock['packages']['']['dependencies']={};self.write()
  with self.assertRaisesRegex(ValueError,'root dependencies'):self.valid()
 def test_bad_integrity(self):
  self.lock['packages']['node_modules/@deepseek-ai/dsh-app-boot']['integrity']='sha512-AAAA';self.write()
  with self.assertRaisesRegex(ValueError,'source or integrity'):self.valid()
 def test_external_tarball_source(self):
  p=self.lock['packages']['node_modules/@deepseek-ai/dsh-app-boot'];p['resolved']=p['resolved'].replace('registry.npmjs.org','untrusted.invalid');self.write()
  with self.assertRaisesRegex(ValueError,'source or integrity'):self.valid()
 def test_no_npm_invocation_on_invalid_lock(self):
  with mock.patch.object(M,'validate_dsh_lock',side_effect=ValueError('bad lock')),mock.patch.object(M.subprocess,'run') as run,mock.patch.object(sys,'argv',[str(P),'--target','ios','--node','/missing/node','--npm','/missing/npm','--cache',str(self.repo/'cache'),'--out',str(self.repo/'output')]):
   with self.assertRaisesRegex(ValueError,'bad lock'):M.main()
   run.assert_not_called();self.assertFalse((self.repo/'output').exists())
if __name__=='__main__':unittest.main()
