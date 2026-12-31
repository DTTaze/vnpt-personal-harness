"""Recognize correspondence tasks and row labels."""

import re
import unicodedata

RECORD = r"[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}"


LIST_HEADINGS = {"yeu cau ho tro", "phieu yeu cau", "hop thu den", "thu dien tu", "support requests", "inbox"}


TICKET_HEADINGS = {"yeu cau ho tro", "phieu yeu cau", "support requests"}


MAIL_HEADINGS = LIST_HEADINGS - TICKET_HEADINGS


RECEIVED_AT = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{2}[./-]\d{2}[./-]\d{4})\s+(\d{2}:\d{2})\b")


ADDRESS = re.compile(r"\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b")


PROFILE_LABELS = ("Kết quả cập nhật", "Mã khách hàng", "Mã lý do", "Địa chỉ mới")


def fold(text):
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(ch for ch in text if not unicodedata.combining(ch))))


def correspondence_task(instruction):
    text = fold(instruction)
    return all(
        phrase in text for phrase in ("yeu cau ho tro", "hop thu", "thu moi nhat", "tra loi", "dinh kem")
    )
