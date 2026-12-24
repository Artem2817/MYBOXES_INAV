import copy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import build_info


class BuildIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        for args in [['init', '-q', '-b', 'inav-9'], ['config', 'user.name', 'Test Builder'],
                     ['config', 'user.email', 'builder@example.invalid']]:
            subprocess.run(['git', '-C', str(self.repo), *args], check=True)
        (self.repo/'source.txt').write_text('source\n')
        subprocess.run(['git', '-C', str(self.repo), 'add', 'source.txt'], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'commit.gpgsign=false', 'commit', '-qm', 'test source'], check=True)
        self.line = {'branch': 'inav-9', 'upstream_tag': '9.1.0', 'upstream_commit': '1'*40}

    def identity(self, revision=20):
        return build_info.collect(self.repo, self.line, revision, 'Test Operator', 1796947200)

    def test_new_dev_series_is_distinct_and_checks_source_branch(self):
        self.line.update(release_series='20261224', release_branch='inav-9')
        self.assertEqual(self.identity(1)['release'], 'MYBOX DEV 1 [20261224]')
        self.assertEqual(self.identity(0)['release'], 'MYBOX local')
        self.line['release_branch'] = 'another-line'
        with self.assertRaisesRegex(ValueError, 'source branch'):
            self.identity(1)
        self.line['release_series'] = 'invalid'
        with self.assertRaises(ValueError):
            build_info.release_label(self.line, 1)

    def test_semantic_version_and_immutable_dev1_revision(self):
        self.line.update(release_series='20261224', build_version='1.0.0')
        info = self.identity(1)
        self.assertEqual(info['release'], 'DEV 1.0.0')
        self.assertEqual(info['build_version'], '1.0.0')
        self.assertEqual(info['upstream_release'], '9.1.0')

    def test_exact_source_author_and_utc_are_embedded(self):
        info = self.identity()
        self.assertEqual(info['release'], 'MYBOX r20-dev')
        self.assertEqual(info['commit'], build_info.git(self.repo, 'rev-parse', 'HEAD'))
        self.assertEqual(info['source_author'], 'Test Builder')
        self.assertEqual(info['build_operator'], 'Test Operator')
        self.assertEqual(info['built_at_utc'], '2026-12-11T00:00:00Z')
        for name, (_, key) in build_info.FIELDS.items():
            self.assertLessEqual(len(('H '+name+':'+info[key]+'\n').encode()), 64)

    def test_uncommitted_source_is_local_and_cannot_be_a_release(self):
        (self.repo/'uncommitted.txt').write_text('edit')
        self.assertEqual(self.identity(0)['release'], 'MYBOX local+dirty')
        with self.assertRaisesRegex(ValueError, 'clean MYBOX source'):
            self.identity()

    def test_wrong_line_and_invalid_revision_are_rejected(self):
        for value in ['-1', '01', '20-dev', '1000000', '1\n20']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                build_info.revision_number(value)
        self.line['branch'] = 'inav-10'
        with self.assertRaisesRegex(ValueError, 'source branch'):
            self.identity()

    def test_feature_and_detached_checkouts_remain_explicit_local_builds(self):
        subprocess.run(['git','-C',str(self.repo),'switch','-qc','test/build-identity'],check=True)
        self.assertEqual(self.identity(0)['branch'], 'test/build-identity')
        with self.assertRaisesRegex(ValueError, 'source branch'):
            self.identity()
        subprocess.run(['git','-C',str(self.repo),'checkout','-q','--detach'],check=True)
        self.assertEqual(self.identity(0)['release'], 'MYBOX local')

    def test_package_rejects_stale_commit_revision_and_line(self):
        info = self.identity()
        info['header_sha256'] = sha256(build_info.header(info).encode()).hexdigest()
        path = self.repo/'mybox-build-info.json'
        path.write_text(json.dumps(info))
        build_info.load_verified(self.repo, self.line, info['commit'], 20)
        for key, value in [('commit', '2'*40), ('revision', 19), ('branch', 'inav-10'), ('upstream_commit', '3'*40)]:
            altered = copy.deepcopy(info); altered[key] = value
            altered['header_sha256'] = sha256(build_info.header(altered).encode()).hexdigest()
            path.write_text(json.dumps(altered))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'does not match'):
                build_info.load_verified(self.repo, self.line, info['commit'], 20)

    def test_hex_requires_all_identity_values_in_the_actual_image(self):
        info = self.identity()
        values = {key for _, key in build_info.FIELDS.values()} | {'build_date', 'build_time'}
        image = b''.join(info[key].encode()+b'\0' for key in values)
        build_info.verify_embedded(image, info)
        changed = copy.deepcopy(info); changed['commit'] = '4'*40
        with self.assertRaisesRegex(ValueError, 'HEX build identity'):
            build_info.verify_embedded(image, changed)


if __name__ == '__main__':
    unittest.main()
