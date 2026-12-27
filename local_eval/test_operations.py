import ast
import hashlib
import subprocess
import sys
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import operations
from scoring import score_jobs


class OperationScoringTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.reference = root / 'reference'
        self.job = root / 'job'

    def write_tree(self, base, files):
        base.mkdir(parents=True, exist_ok=True)
        for rel, content in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding='utf-8')

    def fixture(self, task, answer_obj, output_files, source_files):
        self.task = task
        expected = self.reference / 'job' / (task + '__reference')
        trial = self.job / (task + '__attempt')
        for directory in (expected, trial):
            artifacts = directory / 'artifacts'
            out_dir = artifacts / operations.OUTPUT
            self.write_tree(out_dir, {
                'answer.json': json.dumps(answer_obj, ensure_ascii=False),
                **output_files,
            })
            manifest_entries = [
                {'source': '/app/output', 'destination': 'artifacts/app/output', 'status': 'ok', 'service': None},
            ]
            for rel_dir in operations.source_trees(task):
                self.write_tree(artifacts / rel_dir, source_files[rel_dir.as_posix()])
                manifest_entries.append({
                    'source': f'/{rel_dir.as_posix()}',
                    'destination': f'artifacts/{rel_dir.as_posix()}',
                    'status': 'ok',
                    'service': None,
                })
            (artifacts / 'manifest.json').write_text(json.dumps(manifest_entries), encoding='utf-8')
            (directory / 'result.json').write_text(json.dumps({
                'task_name': 'btc/' + task,
                'task_checksum': 'a' * 64,
                'finished_at': '2026-01-01T00:00:00Z',
                'exception_info': None,
            }), encoding='utf-8')
        files = {
            path.relative_to(self.reference).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in expected.rglob('*') if path.is_file()
        }
        (self.reference / 'manifest.json').write_text(
            json.dumps({'manifest_version': 1, 'files': files}), encoding='utf-8',
        )
        if operations.TASKS[task] in (operations.CONFIG_CHANGE, operations.LOG_ANALYSIS):
            evidence = trial / 'agent/local-files.json'
            evidence.parent.mkdir()
            evidence.write_text(json.dumps({'before': 'b' * 64, 'after': 'b' * 64}), encoding='utf-8')
        return trial / 'artifacts'

    def points(self):
        row = score_jobs([self.job], self.reference, [self.task])['tasks'][0]
        return row['score'], row['status']

    def test_observer_digest_tracks_content_and_names_without_harbor(self):
        module = ast.parse(Path(__file__).with_name("local_observer.py").read_text(encoding="utf-8"))
        probe = next(ast.literal_eval(n.value) for n in module.body if isinstance(n, ast.Assign)
                     and n.targets[0].id == "PROBE")
        root = self.job / "rules"
        self.write_tree(root, {"a/file.txt": b"first", "b.txt": b"second"})
        script = probe.replace("Path('/app/files')", f"Path({str(root)!r})")

        def digest():
            return subprocess.check_output([sys.executable, "-I", "-B", "-c", script], text=True).strip()

        initial = digest()
        self.assertRegex(initial, r"^[a-f0-9]{64}$")
        self.assertEqual(digest(), initial)
        (root / "b.txt").write_bytes(b"edited")
        self.assertNotEqual(digest(), initial)
        (root / "b.txt").write_bytes(b"second")
        (root / "b.txt").rename(root / "renamed.txt")
        self.assertNotEqual(digest(), initial)

    def test_shared_cleanup_equivalence_wrong_and_missing(self):
        answer = {
            'trung_lap': [['a/f1.pdf', 'b/f2.pdf'], ['c/f3.txt', 'd/f4.txt']],
            'giu_lai': ['e/hold1.png', 'e/hold2.pdf'],
        }
        out_files = {
            'da_sap_xep/DA-201/bao_cao.pdf': b'pdf-bytes',
            'da_sap_xep/DA-201/ke_hoach.txt': b'txt-bytes',
        }
        sources = {'app/chia_se': {'a/f1.pdf': b'dup1', 'b/f2.pdf': b'dup1'}}
        art = self.fixture('d3.don-thu-muc-chung.s0102', answer, out_files, sources)
        self.assertEqual(self.points(), (1, 'pass'))

        # A file absent from both trees still has to be present according to the reference manifest.
        relative = 'app/output/da_sap_xep/DA-201/bao_cao.pdf'
        reference_file = self.reference / 'job' / (self.task + '__reference') / 'artifacts' / relative
        reference_file.unlink()
        (art / relative).unlink()
        self.assertEqual(self.points(), (None, 'reference_insufficient'))
        reference_file.write_bytes(b'pdf-bytes')
        (art / relative).write_bytes(b'pdf-bytes')

        # Reordered pairs and groups are equivalent.
        reordered = {
            'trung_lap': [['d/f4.txt', 'c/f3.txt'], ['b/f2.pdf', 'a/f1.pdf']],
            'giu_lai': ['e/hold2.pdf', 'e/hold1.png'],
        }
        (art / 'app/output/answer.json').write_text(json.dumps(reordered), encoding='utf-8')
        self.assertEqual(self.points(), (1, 'pass'))

        # Wrong bytes in copied file.
        (art / 'app/output/da_sap_xep/DA-201/bao_cao.pdf').write_bytes(b'corrupt')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/da_sap_xep/DA-201/bao_cao.pdf').write_bytes(b'pdf-bytes')

        # Extra file outside da_sap_xep.
        extra = art / 'app/output/extra.txt'
        extra.write_text('oops', encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        extra.unlink()

        # Duplicate path across trung_lap groups.
        bad = {'trung_lap': [['a/f1.pdf', 'b/f2.pdf'], ['a/f1.pdf', 'd/f4.txt']], 'giu_lai': answer['giu_lai']}
        (art / 'app/output/answer.json').write_text(json.dumps(bad), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/answer.json').write_text(json.dumps(answer), encoding='utf-8')

        # Mutated source file.
        (art / 'app/chia_se/a/f1.pdf').write_bytes(b'changed')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/chia_se/a/f1.pdf').write_bytes(b'dup1')

        # Missing file and missing answer.json.
        (art / 'app/output/da_sap_xep/DA-201/ke_hoach.txt').unlink()
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/da_sap_xep/DA-201/ke_hoach.txt').write_bytes(b'txt-bytes')
        (art / 'app/output/answer.json').unlink()
        self.assertEqual(self.points(), (0, 'missing_output'))

    def test_personal_data_loai_order_validation_and_evidence(self):
        answer = {
            'tep_du_lieu_ca_nhan': [
                {'tep': 'nhan_su/tl_1.csv', 'loai': ['CCCD', 'SDT']},
                {'tep': 'tai_chinh/tl_2.pdf', 'loai': ['HO_CHIEU']},
            ],
            'khong_chuyen': ['kho_van/tl_3.txt'],
        }
        out_files = {
            'han_che/nhan_su/tl_1.csv': b'csv-bytes',
            'han_che/tai_chinh/tl_2.pdf': b'pdf-bytes',
        }
        sources = {
            'app/chia_se': {'nhan_su/tl_1.csv': b'csv-bytes', 'kho_van/tl_3.txt': b'clean'},
            'app/files': {'danh_muc_loai_tru.txt': b'rules'},
        }
        art = self.fixture('d3.ra-soat-du-lieu-ca-nhan.s0100', answer, out_files, sources)
        self.assertEqual(self.points(), (1, 'pass'))

        # Reordered items and loai list are equivalent.
        reordered = {
            'tep_du_lieu_ca_nhan': [
                {'tep': 'tai_chinh/tl_2.pdf', 'loai': ['HO_CHIEU']},
                {'tep': 'nhan_su/tl_1.csv', 'loai': ['SDT', 'CCCD']},
            ],
            'khong_chuyen': ['kho_van/tl_3.txt'],
        }
        (art / 'app/output/answer.json').write_text(json.dumps(reordered), encoding='utf-8')
        self.assertEqual(self.points(), (1, 'pass'))

        # Reject raw PII or placeholder code in loai.
        bad_loai = {**answer, 'tep_du_lieu_ca_nhan': [{'tep': 'nhan_su/tl_1.csv', 'loai': ['R-123']}]}
        (art / 'app/output/answer.json').write_text(json.dumps(bad_loai), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))

        # Reject overlap between tep_du_lieu_ca_nhan and khong_chuyen.
        overlap = {**answer, 'khong_chuyen': ['nhan_su/tl_1.csv']}
        (art / 'app/output/answer.json').write_text(json.dumps(overlap), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/answer.json').write_text(json.dumps(answer), encoding='utf-8')

        # Missing /app/files manifest entry -> evidence_missing.
        manifest_path = art / 'manifest.json'
        full_manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest_path.write_text(json.dumps(full_manifest[:-1]), encoding='utf-8')
        self.assertEqual(self.points(), (None, 'evidence_missing'))
        manifest_path.write_text(json.dumps(full_manifest), encoding='utf-8')

        # Mutated /app/files -> wrong_output.
        (art / 'app/files/danh_muc_loai_tru.txt').write_bytes(b'tampered')
        self.assertEqual(self.points(), (0, 'wrong_output'))

    def test_backup_restore_validation(self):
        answer = {
            'ban_hong': ['goi_18.tar.gz'],
            'tu_choi': [{'thu_muc': 'ban_giam_doc', 'ly_do': 'NGOAI_QUYEN'}],
        }
        out_files = {'khoi_phuc/phong_ke_toan/so_sach.txt': b'restored'}
        sources = {
            'app/backup': {'muc_luc.csv': b'csv'},
            'app/files': {'yeu_cau.txt': b'req'},
        }
        art = self.fixture('d3.khoi-phuc-sao-luu.s0105', answer, out_files, sources)
        self.assertEqual(self.points(), (1, 'pass'))

        # Wrong archive extension or invalid ly_do.
        bad = {'ban_hong': ['goi_18.zip'], 'tu_choi': answer['tu_choi']}
        (art / 'app/output/answer.json').write_text(json.dumps(bad), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))

        bad_reason = {'ban_hong': answer['ban_hong'], 'tu_choi': [{'thu_muc': 'ban_giam_doc', 'ly_do': 'OTHER'}]}
        (art / 'app/output/answer.json').write_text(json.dumps(bad_reason), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/answer.json').write_text(json.dumps(answer), encoding='utf-8')

        # Extra file inside khoi_phuc.
        extra = art / 'app/output/khoi_phuc/phong_ke_toan/temp.tmp'
        extra.write_bytes(b'tmp')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        extra.unlink()

        # Missing /app/backup -> evidence_missing when removed from manifest.
        manifest_path = art / 'manifest.json'
        full_manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest_path.write_text(json.dumps([e for e in full_manifest if e['source'] != '/app/backup']), encoding='utf-8')
        self.assertEqual(self.points(), (None, 'evidence_missing'))

    def test_config_change_semantic_equivalence_and_strict_rejects(self):
        answer = {
            'da_ap_dung': ['YC-101', 'YC-102'],
            'tu_choi': [{'ma_phieu': 'YC-100', 'ma_ly_do': 'THIEU_THAM_QUYEN'}],
        }
        out_files = {
            'config/app.json': '{\n  "listen": "127.0.0.1:8100",\n  "workers": 6,\n  "audit": true\n}\n',
            'config/portal.env': 'PORT=8100\nWORKERS=6\nBIND_ADDR=127.0.0.1\n',
            'config/portal.service': '[Unit]\nDescription=Portal\n[Service]\nExecStart=/usr/bin/python3 /srv/app.py --port 8100\n',
            'config/portal.conf': 'server {\n    listen 127.0.0.1:8443;\n    location / {\n        proxy_pass http://127.0.0.1:8100;\n    }\n}\n',
            'config/cron.jobs': 'MAILTO=ops@example.vn\n30 4 * * * /usr/local/bin/backup.sh\n',
        }
        sources = {'app/config': {'portal.env': 'PORT=8090\n'}}
        art = self.fixture('d3.sua-cau-hinh.s0100', answer, out_files, sources)
        self.assertEqual(self.points(), (1, 'pass'))

        # Equivalent formatting changes across all 5 config formats.
        equiv = {
            'config/app.json': '{"audit":true,"workers":6,"listen":"127.0.0.1:8100"}',
            'config/portal.env': '# comment\r\nBIND_ADDR = 127.0.0.1\r\n\r\nWORKERS=6\r\nPORT=8100\r\n',
            'config/portal.service': '[Service]\n# note\nExecStart = /usr/bin/python3   /srv/app.py --port 8100\n\n[Unit]\nDescription=Portal\n',
            'config/portal.conf': 'server{ # inline comment\nlocation / { proxy_pass http://127.0.0.1:8100; } listen 127.0.0.1:8443; }',
            'config/cron.jobs': '# header\n30 4 * * *   /usr/local/bin/backup.sh\nMAILTO=ops@example.vn\n',
        }
        self.write_tree(art / 'app/output', equiv)
        self.assertEqual(self.points(), (1, 'pass'))

        # Wrong JSON value type ("6" vs 6).
        (art / 'app/output/config/app.json').write_text('{"listen":"127.0.0.1:8100","workers":"6","audit":true}', encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/config/app.json').write_text(equiv['config/app.json'], encoding='utf-8')

        # Wrong directive in .conf.
        (art / 'app/output/config/portal.conf').write_text(equiv['config/portal.conf'].replace('8100', '8090'), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/config/portal.conf').write_text(equiv['config/portal.conf'], encoding='utf-8')

        # Ticket in both da_ap_dung and tu_choi.
        conflict = {'da_ap_dung': ['YC-100', 'YC-101'], 'tu_choi': answer['tu_choi']}
        (art / 'app/output/answer.json').write_text(json.dumps(conflict), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        (art / 'app/output/answer.json').write_text(json.dumps(answer), encoding='utf-8')

        # Missing config subdir -> missing_output.
        for child in (art / 'app/output/config').iterdir():
            child.unlink()
        (art / 'app/output/config').rmdir()
        self.assertEqual(self.points(), (0, 'missing_output'))

    def test_log_analysis_equivalence_types_and_sources(self):
        answer = {
            'ngay_bao_cao': '2026-04-12',
            'tong_loi': 2,
            'theo_dich_vu': {'auth': 1, 'billing': 1},
            'su_co': [
                {'dich_vu': 'auth', 'ma_loi': 'ERR-1', 'thoi_diem_vn': '2026-04-12 01:02:03'},
                {'dich_vu': 'billing', 'ma_loi': 'ERR-2', 'thoi_diem_vn': '2026-04-12 05:06:07'},
            ],
            'khoang_thieu': [
                {'dich_vu': 'auth', 'tu_gio_vn': '2026-04-12 10:00', 'den_gio_vn': '2026-04-12 12:00'},
            ],
        }
        art = self.fixture('d3.phan-tich-nhat-ky.s0100', answer, {}, {'app/logs': {'a.log': b'log'}})
        self.assertEqual(self.points(), (1, 'pass'))

        # Reordered su_co and theo_dich_vu keys are equivalent.
        reordered = {
            **answer,
            'theo_dich_vu': {'billing': 1, 'auth': 1},
            'su_co': list(reversed(answer['su_co'])),
        }
        (art / 'app/output/answer.json').write_text(json.dumps(reordered), encoding='utf-8')
        self.assertEqual(self.points(), (1, 'pass'))

        # Reject bool or string for integer counts.
        for bad_total in (True, '2', 2.0):
            (art / 'app/output/answer.json').write_text(json.dumps({**answer, 'tong_loi': bad_total}), encoding='utf-8')
            self.assertEqual(self.points(), (0, 'wrong_output'))

        # Reject extra file inside /app/output for log analysis.
        (art / 'app/output/answer.json').write_text(json.dumps(answer), encoding='utf-8')
        (art / 'app/output/notes.txt').write_text('x', encoding='utf-8')
        # Log analysis has no output_tree check, so only answer.json and unchanged_source_files are checked.
        self.assertEqual(self.points(), (1, 'pass'))

        evidence = art.parent / 'agent/local-files.json'
        valid = evidence.read_bytes()
        evidence.unlink()
        self.assertEqual(self.points(), (None, 'evidence_missing'))
        evidence.write_text('{"before":null,"after":null}', encoding='utf-8')
        self.assertEqual(self.points(), (None, 'evidence_missing'))
        evidence.write_text(json.dumps({'before': 'a' * 64, 'after': 'b' * 64}), encoding='utf-8')
        self.assertEqual(self.points(), (0, 'wrong_output'))
        evidence.write_bytes(valid)

        # Deleted log file -> wrong_output.
        (art / 'app/logs/a.log').unlink()
        self.assertEqual(self.points(), (0, 'wrong_output'))


if __name__ == '__main__':
    unittest.main()
