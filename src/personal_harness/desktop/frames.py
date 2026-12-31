"""Preserve diagnostic frames from the task desktop."""

import base64


def preserve_desktop_frame(logs_dir, frame, encoded, *, name):
    extension = {"image/png": "png", "image/jpeg": "jpg"}.get(frame.get("media_type"))
    if extension is None or len(encoded) > 2_800_000:
        return
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data.startswith(b"\x89PNG\r\n\x1a\n" if extension == "png" else b"\xff\xd8\xff"):
            return
        name = f"desktop-{name}.{extension}"
        (logs_dir / name).write_bytes(data)
    except (OSError, ValueError):
        return
    frame["diagnostic_frame"] = name
