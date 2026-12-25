"""Prompt validation and preparation utilities for AutoFlow AI."""

import re

MAX_SUMMARIZE_INPUT_LENGTH = 20_000
MAX_GENERATE_INPUT_LENGTH = 5_000
MAX_INSTRUCTIONS_LENGTH = 2_000

SUMMARIZATION_INSTRUCTIONS = (
    "You are an intelligent task automation assistant. "
    "Summarize the provided text clearly, accurately, and concisely. "
    "Preserve the key points and avoid adding information that is not present in the source text."
)

CONTENT_GENERATION_INSTRUCTIONS = (
    "You are an intelligent task automation assistant. "
    "Generate clear, well-structured, professional content that directly fulfills the user's prompt."
)


class PromptValidationError(ValueError):
    """Raised when user input or prompt instructions fail validation."""


def normalize_text(text: str) -> str:
    """Trim surrounding whitespace and normalize line breaks and excessive blank lines."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return re.sub(r"\n{3,}", "\n\n", normalized)


def validate_text(
    text: object,
    field_name: str = "text",
    max_length: int = MAX_GENERATE_INPUT_LENGTH,
) -> str:
    """Validate that input is a non-empty string within the allowed length limit."""
    if not isinstance(text, str):
        raise PromptValidationError(f"{field_name.capitalize()} must be a valid string.")

    cleaned = normalize_text(text)
    if not cleaned:
        raise PromptValidationError(f"{field_name.capitalize()} cannot be empty.")

    if len(cleaned) > max_length:
        raise PromptValidationError(
            f"{field_name.capitalize()} exceeds the maximum allowed length of {max_length} characters."
        )

    return cleaned


def prepare_custom_prompt(instructions: object, user_input: object) -> tuple[str, str]:
    """Validate and prepare custom system instructions and user input."""
    clean_instructions = validate_text(
        instructions,
        field_name="instructions",
        max_length=MAX_INSTRUCTIONS_LENGTH,
    )
    clean_input = validate_text(
        user_input,
        field_name="input",
        max_length=MAX_SUMMARIZE_INPUT_LENGTH,
    )
    return clean_instructions, clean_input


def prepare_summarization_prompt(text: object) -> tuple[str, str]:
    """Validate text and pair it with summarization instructions."""
    clean_text = validate_text(
        text,
        field_name="text",
        max_length=MAX_SUMMARIZE_INPUT_LENGTH,
    )
    return SUMMARIZATION_INSTRUCTIONS, clean_text


def prepare_generation_prompt(prompt: object) -> tuple[str, str]:
    """Validate a prompt and pair it with content generation instructions."""
    clean_prompt = validate_text(
        prompt,
        field_name="prompt",
        max_length=MAX_GENERATE_INPUT_LENGTH,
    )
    return CONTENT_GENERATION_INSTRUCTIONS, clean_prompt
