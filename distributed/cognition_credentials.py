"""Load an OpenAI credential into the cognitive process without exporting it."""

import os
from pathlib import Path
from stat import S_ISREG

VARIABLE = "OPENAI_API_KEY"
MAX_FILE_BYTES = 16 * 1024
PROJECT_ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = "replace-with-private-openai-api-key"


class CredentialError(ValueError):
    """Credential configuration error with a redacted diagnostic."""


class OpenAICredential:
    __slots__ = ("_value",)

    def __init__(self, value):
        self._value = value

    def __repr__(self):
        return "OpenAICredential(<redacted>)"

    def for_provider(self):
        return self._value


def read_external_key(env_file):
    try:
        path = Path(env_file).expanduser().resolve(strict=True)
        if path.is_relative_to(PROJECT_ROOT):
            raise CredentialError("The OpenAI environment file must be outside the repository.")
        if not S_ISREG(path.stat().st_mode):
            raise CredentialError("The OpenAI environment file must be a regular file.")
        with path.open("rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
    except (OSError, RuntimeError, ValueError) as error:
        if isinstance(error, CredentialError):
            raise
        raise CredentialError("Could not read the OpenAI environment file.") from None
    if len(data) > MAX_FILE_BYTES:
        raise CredentialError("The OpenAI environment file exceeds the size limit.")
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeError:
        raise CredentialError("The OpenAI environment file must be UTF-8.") from None
    key = None
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        if name.strip() != VARIABLE or not separator or key is not None:
            raise CredentialError("Expected one OPENAI_API_KEY assignment in the environment file.")
        value = value.strip()
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise CredentialError("Invalid quoting in the OpenAI environment file.")
            value = value[1:-1]
        key = value
    return key


def consume_openai_credential(env_file=None):
    """Resolve once in the provider process, before it starts any children."""
    value = os.environ.pop(VARIABLE, None)
    if value is None and env_file is not None:
        value = read_external_key(env_file)
    if (
        not value
        or value == PLACEHOLDER
        or any(not 33 <= ord(character) <= 126 or character in "'\"" for character in value)
    ):
        raise CredentialError("Set a valid OPENAI_API_KEY for the cognitive runtime.")
    return OpenAICredential(value)
