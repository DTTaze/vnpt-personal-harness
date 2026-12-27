from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch


class LocalRunTests(unittest.TestCase):
    def test_reuses_a_saved_agent_package_without_changing_the_original(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        with TemporaryDirectory() as root:
            local = Path(root)
            kit = local / 'kit'
            task = kit / 'tasks/public/example'
            task.mkdir(parents=True)
            (task / 'task.toml').write_text('version = "1.0"', encoding='utf-8')
            for name in ('track2.json', 'CHECKSUMS.json', 'RELEASE'):
                (kit / name).write_text('{}', encoding='utf-8')
            previous = local / 'previous/agent-src/personal_harness'
            previous.mkdir(parents=True)
            (previous / '__init__.py').write_text('', encoding='utf-8')
            saved_code = 'VERSION = "previous"\n'
            (previous / 'minimal_harness.py').write_text(saved_code, encoding='utf-8')
            args = cli['configure']().parse_args(['run', '--kit', str(kit), '--agent-source', str(previous)])
            first = local / 'trial'
            first.mkdir()
            _, snapshot = cli['stage_run'](first, args, ('example',))
            self.assertEqual((snapshot / 'personal_harness/minimal_harness.py').read_text(encoding='utf-8'), saved_code)
            self.assertEqual((previous / 'minimal_harness.py').read_text(encoding='utf-8'), saved_code)
            digest = (first / 'agent-source.sha256').read_text(encoding='ascii').strip()
            self.assertRegex(digest, r'^[0-9a-f]{64}$')

    def test_groups_select_the_expected_tasks(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        parser = cli['configure']()
        for name, count in (('inventory', 16), ('payments', 15), ('desktop', 8),
                            ('spreadsheets', 10), ('documents', 8), ('x11', 8), ('web', 18), ('all', 83)):
            args = parser.parse_args(['score', '--group', name, '--job', 'public'])
            self.assertEqual(len(cli['GROUPS'][args.group]), count)
        self.assertEqual(parser.parse_args(['run']).group, 'inventory')

    def test_repeated_task_selects_x11_variants(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        tasks = ['d4.xem-bao-cao.s0100', 'd2.duyet-don-nghi-phep.s0106']
        args = cli['configure']().parse_args(['run', '--task', tasks[0], '--task', tasks[1]])
        self.assertEqual(args.task, tasks)

    def test_default_runs_two_trials_and_writes_progress_for_an_existing_result(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        args = cli['configure']().parse_args(['run', '--model', 'v-flash'])
        with TemporaryDirectory() as root:
            local = Path(root)
            job = local / 'jobs/public'
            trial = job / 'example__attempt'
            trial.mkdir(parents=True)
            (trial / 'result.json').write_text('{}', encoding='utf-8')
            runner = MagicMock()
            runner.__enter__.return_value = runner
            runner.wait.side_effect = [cli['subprocess'].TimeoutExpired('track2', 5), 0]
            collect = cli['collect']
            with patch.object(cli['subprocess'], 'Popen', return_value=runner) as popen, patch.dict(
                collect.__globals__, {'stage_run': MagicMock(return_value=(local, local)),
                                      'score_jobs': MagicMock(return_value={'total': 2})},
            ):
                self.assertEqual(collect(local, args, ('one', 'two')), (job, 0))
            command = popen.call_args.args[0]
            self.assertEqual(command[command.index('-n') + 1], '2')
            self.assertIn('initial_model=vnptai-hackathon-2026/v-flash', command)
            self.assertIn('allow_model_fallback=false', command)
            self.assertTrue((local / 'score-progress.json').is_file())
