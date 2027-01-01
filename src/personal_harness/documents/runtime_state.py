"""Retain observed document sources and verified receipt evidence."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True, kw_only=True)
class InitialDocumentSources:
    pdf_paths: frozenset[str] = frozenset()
    other_paths: frozenset[str] = frozenset()
    single_document_read: bool = False


@dataclass(slots=True, repr=False)
class DocumentEvidence:
    disputed_payers: dict = field(default_factory=dict)
    document_crop_rounds: int = 0
    document_name_crops: dict = field(default_factory=dict)
    document_name_crops_before_request: int = 0
    document_review_frames: dict = field(default_factory=dict)
    document_review_used: bool = False
    image_observed: bool = False
    image_text_paths: list = field(default_factory=list)
    initial_sources: InitialDocumentSources = field(default_factory=InitialDocumentSources)
    last_image_turn: int = 0
    listed_handwritten_images: set = field(default_factory=set)
    opened_handwritten_images: set = field(default_factory=set)
    read_retail_images: set = field(default_factory=set)
    receipt_payer_sources: dict = field(default_factory=dict)
    receipt_reason_attempted: set = field(default_factory=set)
    receipt_reason_crop_attempted: set = field(default_factory=set)
    receipt_reason_crops: dict = field(default_factory=dict)
    receipt_reasons: dict = field(default_factory=dict)
    receipt_refined_crops: dict = field(default_factory=dict)
    receipt_refinement_attempted: set = field(default_factory=set)
    receipt_review_attempted: set = field(default_factory=set)
    receipt_review_written: set = field(default_factory=set)
    receipt_source_numbers: dict = field(default_factory=dict)
    retail_images: set = field(default_factory=set)
    retail_transcriptions: dict = field(default_factory=dict)
    transcription_saved_for_batch: bool = False
