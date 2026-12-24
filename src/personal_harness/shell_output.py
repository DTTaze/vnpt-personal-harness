"""Decode and summarize stdout and stderr captured inside the container."""

import base64
import codecs
import re

from .output_progress import parse_output_receipts


STDOUT_PREVIEW_BYTES = 768
STDERR_PREVIEW_BYTES = 256
UTF8_CONTINUATION_BYTES = bytes(range(0x80, 0xC0))
CAPTURE_PATH = re.compile(r"/tmp/minimal-read\.([A-Za-z0-9]{8})")


def decode_capture_stream(frame, limit, *, tail=False):
    # Base64 preserves the captured bytes across the shell transport.
    size_text, encoded = frame.split(":", 1)
    size = int(size_text)
    preview = base64.b64decode(encoded, validate=True)
    if len(preview) != min(size, limit):
        raise ValueError("Invalid shell preview length")

    truncated = size > limit
    if truncated and tail:
        aligned = preview.lstrip(UTF8_CONTINUATION_BYTES)
        if len(preview) - len(aligned) > 3:
            return size, None
        preview = aligned
    try:
        decoder = codecs.getincrementaldecoder("utf-8")()
        text = decoder.decode(preview, final=not truncated or tail)
    except UnicodeDecodeError:
        return size, None
    if any(ord(char) < 32 and char not in "\t\n\r\f" for char in text) or "\x7f" in text:
        return size, None
    return size, text


def stream_type(size, text):
    if size == 0:
        return "empty"
    return "non_text" if text is None else "text"


def text_position(text):
    return text.count("\n") + 1, len(text.rsplit("\n", 1)[-1]) + 1


def format_stream(directory, stream, size, text, sent, kind):
    label = f"{stream} type={kind} bytes={size} path={directory}/{stream}"
    if kind == "non_text":
        return label + "\n"
    if sent == size:
        return label + f" eof=true\n{text}\n"
    if stream == "stderr":
        return label + f" preview=tail next_line=1 resume=stderr\n{text}\n"
    next_line, next_column = text_position(text)
    return (
        label + f" eof=false next_line={next_line} "
        f"next_column={next_column} resume=stdout\n{text}\n"
    )


def format_shell_output(result):
    try:
        directory, stdout_frame, stderr_frame, *extra_frames = (result.stdout or "").splitlines()
        capture = CAPTURE_PATH.fullmatch(directory)
        if capture is None or len(extra_frames) > 1:
            raise ValueError("Invalid capture path")
        stdout_size, stdout = decode_capture_stream(stdout_frame, STDOUT_PREVIEW_BYTES)
        stderr_size, stderr = decode_capture_stream(stderr_frame, STDERR_PREVIEW_BYTES, tail=True)
    except ValueError:
        error = (result.stderr or "")[:STDERR_PREVIEW_BYTES]
        output = f"exit={result.return_code}\nKhông đọc được phần đầu ra đã lưu.\n{error}"
        return output, {"mode": "capture_error", "tool_response_bytes": len(output.encode("utf-8"))}

    stdout_sent = len((stdout or "").encode("utf-8"))
    stderr_sent = len((stderr or "").encode("utf-8"))
    stdout_type, stderr_type = stream_type(stdout_size, stdout), stream_type(stderr_size, stderr)
    output_id = capture.group(1)
    summarized = (
        stdout is None or stderr is None or stdout_sent < stdout_size or stderr_sent < stderr_size
    )
    if summarized:
        output = f"exit={result.return_code}\n"
        if ((stdout_type == "text" and stdout_sent < stdout_size)
                or (stderr_type == "text" and stderr_sent < stderr_size)):
            output += f"read_output output_id={output_id}\n"
        output += format_stream(directory, "stdout", stdout_size, stdout, stdout_sent, stdout_type)
        output += format_stream(directory, "stderr", stderr_size, stderr, stderr_sent, stderr_type)
    else:
        output = (
            f"exit={result.return_code}\nstdout type={stdout_type} eof=true\n{stdout}\n"
            f"stderr type={stderr_type} eof=true\n{stderr}"
        )
    stats = {
        "mode": "summary" if summarized else "full",
        "capture_dir": directory,
        "output_id": output_id,
        "stdout_type": stdout_type,
        "stderr_type": stderr_type,
        "stdout_bytes_before": stdout_size,
        "stdout_bytes_after": stdout_sent,
        "stderr_bytes_before": stderr_size,
        "stderr_bytes_after": stderr_sent,
        "tool_response_bytes": len(output.encode("utf-8")),
        "stdout_position": text_position(stdout) if stdout_type == "text" else None,
    }
    if extra_frames:
        stats["receipts"] = parse_output_receipts(extra_frames[0])
    return output, stats
