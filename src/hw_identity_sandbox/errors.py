"""Application error types. Messages are safe to show to a user."""


class SandboxError(Exception):
    """Base class for expected, user-facing failures."""


class ProfileFormatError(SandboxError):
    """A profile has invalid data or an unsupported format."""


class StorageError(SandboxError):
    """Local storage could not be read or written."""


class EnvironmentStateError(SandboxError):
    """An action needs a running test environment."""


class ValidationError(SandboxError):
    """User input or profile data failed validation."""


class ProviderError(SandboxError):
    """A read-only system data provider failed."""


class ExportError(SandboxError):
    """A profile bundle could not be written."""
