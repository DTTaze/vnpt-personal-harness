"""Route observed images to their source records and model context."""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING

from personal_harness.desktop.frames import preserve_desktop_frame
from personal_harness.web.evidence.sources import web_ocr_visual_source

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, ToolState, TurnState

IMAGE_RESULT_TOOLS = frozenset(
    {"view_image", "view_screen", "view_remote_screen", "view_pdf_matches", "index_pdfs"}
)
WEB_OCR_IMAGE_PART_LIMIT = 8


@dataclass(frozen=True, slots=True)
class _ObservedImage:
    frame: dict
    pixels: str
    path: str | None

    @property
    def region(self) -> list[int] | None:
        return self.frame.get("region")

    @property
    def page(self) -> int | None:
        return self.frame.get("page")

    def image_part(self) -> dict:
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{self.frame['media_type']};base64,{self.pixels}"},
        }


async def capture_web_ocr_preview(run: RunState, turn: TurnState, tool: ToolState) -> None:
    if not run.task.web_task.enabled or len(turn.images) >= WEB_OCR_IMAGE_PART_LIMIT:
        return
    source = web_ocr_visual_source(tool.call.function.name, tool.arguments, tool.result)
    if not source or (source["path"], source.get("page")) in run.web.image_paths:
        return
    view = SimpleNamespace(name="view_image", arguments=json.dumps(source))
    _, frame = await run.run_tool(run.environment, view)
    if frame.get("image_base64"):
        tool.result["visual"] = frame


def observe_images(run: RunState, turn: TurnState, tool: ToolState) -> None:
    task = run.task
    for number, frame in enumerate(_image_frames(tool, task.customer_correspondence), 1):
        pixels = frame.pop("image_base64", None)
        if not pixels:
            continue
        path = frame.get("path") or tool.result.get("index_path") or tool.arguments.get("path")
        image = _ObservedImage(frame, pixels, path)
        run.documents.image_observed = True
        run.documents.last_image_turn = turn.index
        _remember_viewed_source(run, tool.call.function.name, image)
        caption = _image_caption(run, tool, image)
        if tool.remote_call:
            _preserve_debug_frame(run, turn, image, number)
        parts = [{"type": "text", "text": caption}, image.image_part()]
        if (
            tool.remote_call
            and task.customer_correspondence
            and frame.get("target_label") == "Giấy chứng nhận"
        ):
            run.correspondence.previews[path] = parts[1]
        turn.images.extend(parts)
        if tool.call.function.name == "view_image":
            _remember_document_review(run, turn, image, parts)


def _image_frames(tool: ToolState, customer_correspondence: bool) -> list[dict]:
    result = tool.result
    if tool.x11_call or tool.call.function.name in IMAGE_RESULT_TOOLS:
        frames = [*result.get("checkpoints", []), result]
        if tool.remote_call and customer_correspondence:
            previews = [frame["certificate_preview"] for frame in frames if "certificate_preview" in frame]
            frames.extend(previews)
        return frames
    return [visual] if (visual := result.get("visual")) else []


def _remember_viewed_source(run: RunState, tool_name: str, image: _ObservedImage) -> None:
    task = run.task
    documents = run.documents
    path = image.path
    if path and not image.region:
        run.tree.remember_image_source(path)
        if task.web_task.enabled and not image.frame.get("panels"):
            run.web.image_paths.add((path, image.page))
    if tool_name != "view_image":
        return
    if (
        task.document_task.handwritten
        and path
        and not image.region
        and path not in documents.opened_handwritten_images
    ):
        documents.opened_handwritten_images.add(path)
        documents.transcription_requested = False
    if (
        task.document_task.retail_receipts
        and path in documents.retail_images
        and path not in documents.read_retail_images
    ):
        documents.read_retail_images.add(path)
        documents.transcription_requested = False


def _image_caption(run: RunState, tool: ToolState, image: _ObservedImage) -> str:
    frame = image.frame
    call = tool.call
    description = f"Ảnh từ {call.function.name} {call.id}"
    if image.path:
        description += f": {image.path}"
    description += f", vùng {image.region or 'toàn ảnh'}."
    if run.task.document_task.handwritten and frame.get("size"):
        description += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
    if frame.get("panels"):
        description += " Số trên ảnh ứng với từng tệp và trang trong panels."
    if "after_action" in frame:
        description += f" Chụp sau {frame['after_action']} thao tác trong lô."
    if target := frame.get("target_label"):
        description += f" Chi tiết đã mở từ nhãn {target}."
    if tool.remote_call:
        description += _desktop_label_caption(tool, frame)
    if frame.get("coordinates"):
        description += " Các vạch ở viền là tọa độ gốc trên màn hình."
    return description


def _desktop_label_caption(tool: ToolState, frame: dict) -> str:
    caption = ""
    if frame is tool.result and frame.get("link_labels"):
        links = [f"{link['text'][:64]} tại {link['center']}" for link in frame["link_labels"][:10]]
        caption += " Liên kết đang thấy: " + " | ".join(links)
    if frame.get("controls"):
        controls = [
            f"{item.get('text') or ('Ô nhập' if item['kind'] == 'field' else 'Nút')} tại {item['center']}"
            for item in frame["controls"][:12]
        ]
        caption += " Tâm điều khiển trong ảnh này: " + " | ".join(controls)
    return caption


def _preserve_debug_frame(run: RunState, turn: TurnState, image: _ObservedImage, number: int) -> None:
    if run.agent.options.desktop_trace_frames and (turn.index <= 3 or turn.index % 4 == 0):
        name = f"{turn.index:03}-{len(turn.step['tool_calls']) + 1:02}-{number:02}"
        preserve_desktop_frame(run.agent.logs_dir, image.frame, image.pixels, name=name)


def _remember_document_review(
    run: RunState, turn: TurnState, image: _ObservedImage, parts: list[dict]
) -> None:
    documents = run.documents
    path, region = image.path, image.region
    if turn.refine_payers and path in turn.refine_payers and region:
        documents.receipt_refined_crops[path] = parts
    if turn.refine_reasons and path in turn.refine_reasons and region:
        documents.receipt_reason_crops[path] = parts
    task = run.task.document_task
    if (
        task.handwritten
        and not documents.document_review_used
        and path in documents.opened_handwritten_images
    ):
        key = path, image.page, tuple(region or ())
        documents.document_review_frames[key] = parts
        if task.handwritten_names and region and (path, image.page, ()) in turn.crop_candidates:
            documents.document_name_crops[key[:2]] = key
