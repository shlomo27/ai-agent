"""An action that cannot be done, and why, in the customer's language."""
from __future__ import annotations


class ToolError(Exception):
    def __init__(self, en: str, he: str = ""):
        super().__init__(en)
        self.he = he or en

    def text(self, language: str) -> str:
        return self.he if language == "he" else str(self)
