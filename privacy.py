"""Mask personal data before it reaches the LLM or the saved chats."""
import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NRIC = re.compile(r"\b[STFGM]\d{7}[A-Z]\b", re.IGNORECASE)
SECRET = re.compile(r"\b(cvv|cvc|pin|otp|passcode)\b(\s*(?:code|number)?\s*(?:is|:|=)?\s*)\d{3,8}\b",
                    re.IGNORECASE)
PASSWORD = re.compile(r"\b(password)\b(\s*(?:is|:|=)\s*)\S+", re.IGNORECASE)
LONG_NUMBER = re.compile(r"(?<!\d)\+?\d(?:[ -]?\d){8,18}(?!\d)")   # 9 to 19 digits
SG_PHONE = re.compile(r"(?<!\d)[3689]\d{3}[ -]?\d{4}(?!\d)")


def is_card(digits: str) -> bool:
    """Luhn check: the checksum that every real card number passes."""
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, digit in enumerate(reversed(digits)):
        n = int(digit)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def _mask_number(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group())
    return f"[card ending {digits[-4:]}]" if is_card(digits) else "[number]"


def mask(text: str) -> str:
    text = EMAIL.sub("[email]", text)
    text = NRIC.sub("[ID number]", text)
    text = PASSWORD.sub(r"\1\2[secret]", text)
    text = SECRET.sub(r"\1\2[secret]", text)
    text = LONG_NUMBER.sub(_mask_number, text)
    return SG_PHONE.sub("[phone]", text)


def mask_message(message):
    """Return a copy of a chat message with its text masked."""
    if isinstance(message.content, str):
        return message.model_copy(update={"content": mask(message.content)})
    blocks = [
        {**b, "text": mask(b["text"])} if isinstance(b, dict) and b.get("type") == "text" else b
        for b in message.content
    ]
    return message.model_copy(update={"content": blocks})
