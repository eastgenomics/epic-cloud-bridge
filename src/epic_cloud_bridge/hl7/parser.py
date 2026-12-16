"""Minimal HL7 v2 parsing (stdlib only).

Only what the gateway needs: split a message into segments and fields,
honouring the delimiters declared in MSH-1/MSH-2, and decode escapes.
"""

import re
from dataclasses import dataclass, field


class HL7ParseError(ValueError):
    pass


@dataclass
class Message:
    segments: list[list[str]]
    field_separator: str = "|"
    component_separator: str = "^"
    repetition_separator: str = "~"
    escape_character: str = "\\"
    subcomponent_separator: str = "&"
    raw_text: str = field(default="", repr=False)

    def all_segments(self, segment_name: str) -> list[list[str]]:
        """Every segment with this name, e.g. all NTE segments."""
        return [
            segment for segment in self.segments if segment[0] == segment_name
        ]

    def single_segment(self, segment_name: str) -> list[str]:
        """The one segment with this name; raises if absent or repeated."""
        matching_segments = self.all_segments(segment_name)
        if len(matching_segments) != 1:
            raise HL7ParseError(
                f"expected exactly one {segment_name} segment, "
                f"found {len(matching_segments)}"
            )
        return matching_segments[0]

    def get_value(
        self,
        segment: list[str],
        field_number: int,
        component_number: int = 0,
    ) -> str:
        """Value at an HL7 position, e.g. PID-5.1 -> (pid_segment, 5, 1).

        Field and component numbers are 1-based as in the HL7 spec.
        component_number=0 returns the whole field.

        MSH is special: MSH-1 is the field separator itself, so MSH-n
        sits at list position n-1 instead of n.
        """
        if segment[0] == "MSH":
            list_position = field_number - 1
        else:
            list_position = field_number

        if list_position >= len(segment):
            return ""

        value = segment[list_position]

        if component_number:
            first_repetition = value.split(self.repetition_separator)[0]
            components = first_repetition.split(self.component_separator)
            if component_number <= len(components):
                value = components[component_number - 1]
            else:
                value = ""

        return self.unescape(value)

    def unescape(self, value: str) -> str:
        """Decode HL7 escape sequences such as \\F\\ back to delimiters."""
        escape = re.escape(self.escape_character)
        escape_code_to_character = {
            "F": self.field_separator,
            "S": self.component_separator,
            "R": self.repetition_separator,
            "E": self.escape_character,
            "T": self.subcomponent_separator,
        }
        return re.sub(
            rf"{escape}([FSRET]){escape}",
            lambda match: escape_code_to_character[match.group(1)],
            value,
        )


def parse(raw_text: str) -> Message:
    """Parse a raw HL7 v2 message; segments may end in CR, LF or CRLF."""
    normalised_text = (
        raw_text.strip().replace("\r\n", "\r").replace("\n", "\r")
    )
    if not normalised_text.startswith("MSH"):
        raise HL7ParseError("message does not start with MSH")

    # MSH-1 is the character straight after "MSH"; MSH-2 holds the other
    # four delimiters in a fixed order: component, repetition, escape,
    # subcomponent.
    field_separator = normalised_text[3]
    encoding_characters = normalised_text[4:8]
    if len(encoding_characters) < 4:
        raise HL7ParseError("MSH-2 encoding characters incomplete")

    segments = [
        segment_text.split(field_separator)
        for segment_text in normalised_text.split("\r")
        if segment_text.strip()
    ]

    return Message(
        segments=segments,
        field_separator=field_separator,
        component_separator=encoding_characters[0],
        repetition_separator=encoding_characters[1],
        escape_character=encoding_characters[2],
        subcomponent_separator=encoding_characters[3],
        raw_text=raw_text,
    )
