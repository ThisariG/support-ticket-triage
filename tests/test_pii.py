from __future__ import annotations

from app import pii


def test_all_fabricated_pii_is_removed(pii_tickets):
    for ticket in pii_tickets:
        redacted = pii.redact(ticket["subject"] + "\n" + ticket["body"])
        for value in ticket["_pii_values"]:
            assert value not in redacted.text, (ticket["ticket_id"], value, redacted.text)


def test_same_value_gets_same_placeholder():
    result = pii.redact("Mail a@example.com, then a@example.com again, then b@example.com")
    assert result.text == "Mail [EMAIL_1], then [EMAIL_1] again, then [EMAIL_2]"
    assert result.entities == {"[EMAIL_1]": "a@example.com", "[EMAIL_2]": "b@example.com"}
    assert result.counts == {"EMAIL": 2}


def test_ordinary_numbers_are_kept():
    text = "Exporting fails with error code 500 on invoice 2291, version 3.2.1"
    assert pii.redact(text).text == text


def test_card_needs_valid_checksum():
    assert "[CARD_1]" in pii.redact("card 4111 1111 1111 1111").text
    assert "CARD" not in pii.redact("order 1234 5678 9012 3456").text


def test_signoff_words_are_not_names():
    assert pii.redact("Thanks, Best regards, Support Team").counts.get("NAME") is None


def test_back_to_back_signoff_words():
    """'Thanks.' followed by 'Cheers, Laura' used to hide the name."""
    assert "Laura" not in pii.redact("The bill is wrong. Thanks.\nCheers, Laura").text
    assert "Anthony Sawyer" not in pii.redact("Please fix it. Thanks.\nSincerely,\nAnthony Sawyer").text


def test_name_shapes_and_formats():
    assert "O'Neil" not in pii.redact("Kind regards, Siobhan O'Neil").text
    assert "Smith-Jones" not in pii.redact("Hi, my name is Ann Smith-Jones.").text
    assert "Best" in pii.redact("Best wishes. Thanks for your help.").text   # ordinary words kept


def test_phone_and_account_formats():
    assert pii.redact("call (202) 555-0143 today").text == "call [PHONE_1] today"
    assert "48213-77" not in pii.redact("My account number is 48213-77.").text
