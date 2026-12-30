import json
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch


class LocalRunTests(unittest.TestCase):
    def test_single_pass_changes_only_infrastructure_retries(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        args = cli['configure']().parse_args(['run', '--single-pass'])
        with TemporaryDirectory() as root:
            local = Path(root)
            with patch.object(cli['subprocess'], 'Popen') as popen, patch.dict(
                cli['collect'].__globals__, {'stage_run': MagicMock(return_value=(local, local))},
            ):
                popen.return_value.__enter__.return_value.wait.return_value = 0
                cli['collect'](local, args, ('one',))
            command = popen.call_args.args[0]
            runner = MagicMock()
            runner.cli.main.side_effect = lambda exec_harbor: exec_harbor(
                ['run', '-k', '1', '--max-retries', '2', '-n', '1'], local, {})
            with patch.dict('sys.modules', {'track2': runner}), self.assertRaises(SystemExit):
                exec(command[command.index('-c') + 1], {})
            runner.cli.run_harbor.assert_called_once_with(
                ['run', '-k', '1', '--max-retries', '0', '-n', '1'], local, {})

    def test_latest_completed_rejects_different_gateway_or_fallback_models(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        config = {'agents': [{'model_name': 'v-flash', 'base_url': 'https://one.example/v1', 'kwargs': {'max_turns': 12}}]}
        with TemporaryDirectory() as root:
            runs = [Path(root) / name for name in ('first', 'retry')]
            jobs = [run / 'jobs/public' for run in runs]
            models = ['vnptai-hackathon-2026/v-flash', 'vnptai-hackathon-2026/v-swift']
            for run, job in zip(runs, jobs):
                job.mkdir(parents=True)
                (run / 'agent-source.sha256').write_text('source', encoding='ascii')
                (job / 'config.json').write_text(json.dumps(config), encoding='utf-8')
                (run / 'model-options.json').write_text(json.dumps({'models': models}), encoding='utf-8')
            cli['require_matching_run_options'](jobs)
            env_file = Path(root) / 'team.env'
            env_file.write_text('VNPTAI_API_KEY=fixture-secret\nexport VNPTAI_MODELS="' + ', '.join(models) + '"\n')
            self.assertEqual(cli['configured_models'](env_file), models)
            (runs[-1] / 'model-options.json').write_text(json.dumps({'models': models[:1]}), encoding='utf-8')
            with self.assertRaises(ValueError):
                cli['require_matching_run_options'](jobs)
            (runs[-1] / 'model-options.json').unlink()
            config['agents'][0]['base_url'] = 'https://two.example/v1'
            (jobs[-1] / 'config.json').write_text(json.dumps(config), encoding='utf-8')
            with self.assertRaises(ValueError):
                cli['require_matching_run_options'](jobs)

    def test_latest_completed_combines_matching_packages_with_the_local_observer(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        with TemporaryDirectory() as root:
            runs = [Path(root) / name for name in ('first', 'observed')]
            jobs = [run / 'jobs/public' for run in runs]
            wrapper = runs[1] / 'agent-src/local_observer.py'
            for run, job, entry in zip(runs, jobs, (cli['AGENT'], cli['OBSERVED_AGENT']), strict=True):
                job.mkdir(parents=True)
                snapshot = run / 'agent-src'
                package = snapshot / 'personal_harness'
                package.mkdir(parents=True)
                (package / 'minimal_harness.py').write_text('VERSION = 1\n', encoding='utf-8')
                if entry == cli['OBSERVED_AGENT']:
                    wrapper.write_bytes(Path(__file__).with_name(wrapper.name).read_bytes())
                (run / 'agent-source.sha256').write_text(cli['source_digest'](snapshot), encoding='ascii')
                (job / 'config.json').write_text(json.dumps({'agents': [{'import_path': entry, 'kwargs': {'max_turns': 24}}]}),
                                                 encoding='utf-8')
            cli['require_matching_run_options'](jobs)
            wrapper.write_text('raise RuntimeError("different wrapper")\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                cli['require_matching_run_options'](jobs)
            (runs[1] / 'agent-source.sha256').write_text(cli['source_digest'](wrapper.parent), encoding='ascii')
            with self.assertRaisesRegex(ValueError, 'observer'):
                cli['require_matching_run_options'](jobs)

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
                            ('spreadsheets', 10), ('documents', 8), ('x11', 8), ('web', 18), ('operations', 17), ('all', 100)):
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

    def test_final_score_does_not_resolve_relative_ground_truth_after_harbor(self):
        cli = runpy.run_path(str(Path(__file__).with_name('track2')))
        with TemporaryDirectory() as root:
            directory = Path(root)
            options = ['local', 'run', '--ground-truth', 'relative/reference']
            ground_truth = Path('relative/reference').resolve()
            job = directory / 'jobs/public'
            report = {'tasks': [], 'passed': 0, 'scored': 0, 'total': 0}
            main = cli['main']
            with patch('os.getcwd', wraps=os.getcwd) as getcwd, patch.dict(main.__globals__, {
                'new_run': MagicMock(return_value=directory), 'score_jobs': MagicMock(return_value=report),
                'write_report': MagicMock(), 'print': MagicMock(),
            }):
                def collect(*args):
                    getcwd.side_effect = FileNotFoundError('current directory unavailable after Harbor')
                    return job, 0

                with patch.dict(main.__globals__, {'collect': collect}):
                    self.assertEqual(main(options), 0)
                self.assertEqual(main.__globals__['score_jobs'].call_args.args[1], ground_truth)
