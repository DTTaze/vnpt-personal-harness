from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch


class LocalRunTests(unittest.TestCase):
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
