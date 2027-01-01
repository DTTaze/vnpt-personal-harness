import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from harbor.models.agent.context import AgentContext

from personal_harness.agent.trajectory import add_step, write_trajectory


class TrajectoryTests(TestCase):
    def test_credentials_are_redacted_in_structured_metadata_and_serialized_messages(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "trajectory.json"
            headers = {
                "Authorization": "Basic header-credential==",
                "X-API-Key": "header-other-key",
                "sessionid": "session-credential",
                "cookie_file": "/app/fixture.session",
            }
            context = AgentContext(metadata={"entries": ("fixture-gateway-key", headers)})
            trajectory = {"steps": [], "session_id": "trial-identifier", "extra": {"fixture": "kept"}}
            add_step(
                trajectory,
                "tool",
                'Authorization: Basic message-credential==; VNPTAI_API_KEY="different-gateway-key" '
                + json.dumps({"x-api-key": "serialized-header-key"})
                + "\nX-API-Key: raw-header-key\nCookie: access=raw-access-cookie; refresh=raw-refresh-cookie",
            )

            write_trajectory(destination, trajectory, context, "fixture-gateway-key")

            raw = destination.read_text(encoding="utf-8")
            for credential in ("fixture-gateway-key", "header-credential", "header-other-key", "session-credential",
                               "message-credential", "different-gateway-key", "serialized-header-key", "raw-header-key",
                               "raw-access-cookie", "raw-refresh-cookie"):
                self.assertNotIn(credential, raw)
            saved = json.loads(raw)
            self.assertEqual(saved["session_id"], "trial-identifier")
            self.assertEqual(saved["extra"]["fixture"], "kept")
            self.assertEqual(saved["extra"]["run_metadata"]["entries"][1]["cookie_file"], "/app/fixture.session")
            self.assertEqual(trajectory["extra"], {"fixture": "kept"})
            self.assertNotIn("final_metrics", trajectory)
            self.assertEqual(headers["sessionid"], "session-credential")

    def test_failed_publication_preserves_the_previous_trajectory_and_unrelated_temporary_file(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "trajectory.json"
            other = destination.with_suffix(".tmp")
            previous = b'{"steps": ["previous"]}'
            destination.write_bytes(previous)
            other.write_bytes(b"independent fixture")

            with (
                patch.object(Path, "replace", side_effect=PermissionError("fixture blocked")),
                self.assertRaisesRegex(PermissionError, "fixture blocked"),
            ):
                write_trajectory(destination, {"steps": []}, AgentContext(), "")

            self.assertEqual(destination.read_bytes(), previous)
            self.assertEqual(other.read_bytes(), b"independent fixture")
            self.assertEqual(set(destination.parent.iterdir()), {destination, other})

    def test_replace_retries_with_bounded_windows_sharing_delays(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "trajectory.json"
            destination.write_text('{}', encoding="utf-8")
            locked = PermissionError("Windows sharing fixture")
            locked.winerror = 32
            with (
                patch.object(Path, "replace", side_effect=locked) as replace,
                patch("personal_harness.agent.trajectory.time.sleep") as wait,
                self.assertRaises(PermissionError),
            ):
                write_trajectory(destination, {"steps": []}, AgentContext(), "")

            self.assertEqual(replace.call_count, 4)
            self.assertEqual([call.args[0] for call in wait.call_args_list], [0.01, 0.02, 0.04])
            self.assertEqual(list(destination.parent.iterdir()), [destination])
            self.assertEqual(json.loads(destination.read_text(encoding="utf-8")), {})
