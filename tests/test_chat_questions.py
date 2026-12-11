"""The booking assistant answers questions instead of forcing the booking form."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.ai import _tidy, classify_message  # noqa: E402

NONE = {}


def test_questions_are_answered():
    for msg in ["Hi, could you help me understand the different nail sets available? Answer in points form",
                "Don't ask me the dates yet, first tell me what different nail sets are available",
                "How much is French tip?", "when is my appointment?", "hello", "Berapa harga gel?", "你们有什么款式？"]:
        assert classify_message(msg, {"service": "Gel French tip"} if "French" in msg else NONE) == "question", msg
    assert classify_message("Are you open on Sunday?", {"date": "2026-12-13"}) == "question"


def test_bookings_still_book():
    assert classify_message("French tip this Saturday afternoon", {"service": "Gel French tip", "date": "2026-12-12"}) == "booking"
    assert classify_message("Is Saturday free for a gel manicure?", {"service": "Gel manicure", "date": "2026-12-12"}) == "booking"
    assert classify_message("tomorrow", {"date": "2026-12-11"}) == "booking"
    assert classify_message("gel manicure", {"service": "Gel manicure"}) == "booking"


def test_tidy_removes_markdown():
    assert _tidy("**Sets:**\n- Gel\n* French") == "Sets:\n• Gel\n• French"
