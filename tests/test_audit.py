import datetime
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from be_eid_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Belgian eID card number', 'Belgium eID card number', 'eID-kaartnummer', 'Belgian electronic Identity Card Number'):
            self.assertEqual(claims('We validate ' + subject + '.'), (True, False))
            self.assertEqual(claims(subject + ' verification works.'), (True, False))
            self.assertEqual(claims('We do not check ' + subject + '.'), (False, True))
        self.assertEqual(claims('No checking Belgian electronic Identity Card Number; verify Belgian eID card number.'), (True, True))
        self.assertEqual(claims(prose('```python\nvalidate Belgian eID card number\n```\n~~~\ncheck Belgian electronic Identity Card Number\n~~~')), (False, False))
        self.assertEqual(claims('We validate eID.'), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.be.eid\nstdnum.be.eid.validate(x)',
                       'import stdnum.be.eid as p\np.is_valid(x)',
                       'from stdnum.be import eid as p\np.is_valid(x)',
                       'from stdnum.be.eid import validate as check\ncheck(x)',
                       'from custom import is_valid_eid\nis_valid_eid(x)',
                       'obj.check_eid(x)', 'verify_eid(x)', 'validate_be_eid(x)',
                       'validate_belgian_eid(x)', 'validate_belgium_eid(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.be.eid import validate\nvalidate = other\nvalidate(x)',
                       'from stdnum.be import eid\neid: object = other\neid.validate(x)',
                       'from stdnum.be.eid import validate as validate_eid\nvalidate_eid = other\nvalidate_eid(x)',
                       'def validate(x): pass\nvalidate(x)',
                       'import stdnum.be.nn\nstdnum.be.nn.validate(x)',
                       'import stdnum.be.bis\nstdnum.be.bis.validate(x)',
                       'from stdnum.be.bis import validate as validate_eid\nvalidate_eid(x)',
                       'from stdnum.be.nn import validate as validate_eid\nvalidate_eid(x)',
                       'import stdnum.be.nn as p\np.check_eid(x)',
                       'from stdnum.be import nn as validate_eid\nvalidate_eid(x)',
                       'from stdnum.be import eid as p\np = other\np.check_eid(x)', 'broken !'):
            self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Belgian eID card number.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.be.eid import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'be_eid_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-be-eid-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate Belgian electronic Identity Card Number.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.be.eid import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-be-eid-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(subprocess.run([sys.executable, '-m', 'be_eid_validation_claim_audit', 'audit', str(root / 'missing')], env=env, capture_output=True).returncode, 1)

    def test_self_audit(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))

    def test_version(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
        result = subprocess.run([sys.executable, '-m', 'be_eid_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_eid(self):
        from stdnum.be import eid
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidChecksum
        for name in ('validate', 'is_valid', 'compact', 'format'):
            self.assertTrue(callable(getattr(eid, name)))
        for name in ('calc_check_digit', 'info', 'split', 'mask', 'checksum', 'get_type'):
            self.assertFalse(hasattr(eid, name))
        for value, expected in (('000-0011032-71', '000001103271'), ('591-1917064-58', '591191706458'), ('591-2010999-97', '591201099997'), ('591191706458', '591191706458'), ('591 1917064 58', '591191706458'), ('591.1917064.58', '591191706458'), ('591/1917064/58', '591191706458'), (' 591-1917064-58 ', '591191706458'), ('５９１１９１７０６４５８', '591191706458')):
            self.assertEqual(eid.validate(value), expected)
            self.assertTrue(eid.is_valid(value))
        for value, expected in (('591191706458', '591-1917064-58'), ('', '--'), ('abc', 'ABC--')):
            self.assertEqual(eid.format(value), expected)
        self.assertEqual(eid.compact(' a-b.c/d '), 'ABCD')
        for exc, values in ((InvalidFormat, ('', 'abc', '59119170645A', '000000000000')), (InvalidLength, ('59119170645', '5911917064580')), (InvalidChecksum, ('000-0011032-25', '591191706459'))):
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(exc):
                        eid.validate(value)
                    self.assertFalse(eid.is_valid(value))


if __name__ == '__main__':
    unittest.main()
