"""Application service: environment lifecycle, profiles, exports and diagnostics."""

from __future__ import annotations

import platform
import sys
import threading
import uuid
from dataclasses import replace
from pathlib import Path

from . import APP_NAME, __version__
from .backup_crypto import backup_encryption_self_test, passphrase_encryption_available
from .capabilities import (
    CapabilityProvider,
    HostCapabilities,
    MockCapabilityProvider,
    WindowsCapabilityProvider,
    vtpm_readiness_reason,
)
from .compatibility import CheckResult, build_compatibility_report, overall_status, summarize_checks
from .diagnostics import close_logging, configure_logging, shorten_session_id
from .errors import (
    EnvironmentStateError,
    ProviderError,
    SandboxError,
    StorageError,
    ValidationError,
)
from .generator import ProfileGenerator, rename_profile
from .inventory import (
    InventoryProvider,
    MockInventoryProvider,
    PhysicalSnapshot,
    WindowsInventoryProvider,
    unavailable_snapshot,
)
from .cleaner.models import format_bytes
from .models import (
    HardwareProfile,
    Lifetime,
    clean_name,
    simulated_values,
    utc_now,
    validate_name,
    validate_profile,
)
from .provisioning import export_bundle
from .settings import BackupPolicy
from .store import (
    BackupIntegrityReport,
    InstanceLock,
    ProfileBackupRecord,
    ProfileStore,
    SessionOpenResult,
    SessionState,
    atomic_write_text,
)


class SandboxService:
    """Owns all mutable state. Thread-safe: slow provider calls run outside the lock."""

    def __init__(
        self,
        data_dir: Path | str,
        *,
        inventory_provider: InventoryProvider | None = None,
        capability_provider: CapabilityProvider | None = None,
        generator: ProfileGenerator | None = None,
    ) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.store = ProfileStore(self.data_dir)
        try:
            self.logger, self.memory_log = configure_logging(self.store.logs_dir)
        except OSError as exc:
            raise StorageError(f"Could not open the diagnostic log: {exc}") from exc
        self._drain_store_warnings()

        self.inventory_provider: InventoryProvider = inventory_provider or WindowsInventoryProvider()
        self.capability_provider: CapabilityProvider = capability_provider or WindowsCapabilityProvider()
        self.generator = generator or ProfileGenerator()

        self._lock = threading.RLock()
        self._instance_lock = InstanceLock(self.data_dir / ".instance.lock")
        self._started = False
        self.environment_active = False
        self.session: SessionState | None = None
        self.current_profile: HardwareProfile | None = None
        self.current_dirty = False  # True when the current saved profile has unsaved edits.
        self.saved_profiles: list[HardwareProfile] = []
        self.inventory: PhysicalSnapshot | None = None
        self.capabilities: HostCapabilities | None = None
        self.cleaner = None  # Optional CleanerService, attached by the GUI or tests.
        self._logging_closed = False
        self.startup_discarded = 0
        self.startup_notes: list[str] = []

    # ------------------------------------------------------------------ helpers
    def _drain_store_warnings(self) -> None:
        for warning in self.store.take_warnings():
            self.logger.warning("%s", warning)

    def _require_started(self) -> None:
        if not self._started:
            raise EnvironmentStateError("The application service has not been started.")

    def _require_active(self) -> None:
        self._require_started()
        if not self.environment_active or self.session is None:
            raise EnvironmentStateError(
                "The test environment is stopped. Start or restart it to work with simulated profiles."
            )

    def _require_current(self, action: str) -> HardwareProfile:
        if self.current_profile is None:
            raise EnvironmentStateError(f"Select or generate a simulated profile before you {action}.")
        return self.current_profile

    def _reload_saved_locked(self) -> None:
        self.saved_profiles = self.store.list_saved()
        self._drain_store_warnings()

    def _reload_session_locked(self) -> None:
        """Refresh the in-memory session after a temporary profile is removed."""
        state = self.store.load_session()
        if state is not None:
            self.session = state
        self._drain_store_warnings()

    def _open_environment_locked(self) -> tuple[SessionOpenResult, list[HardwareProfile]]:
        """Read saved profiles and open a new session without changing in-memory state."""
        saved = self.store.list_saved()
        self._drain_store_warnings()
        result = self.store.open_session()
        for warning in result.warnings:
            self.logger.warning("%s", warning)
        return result, saved

    def _commit_environment_locked(self, result: SessionOpenResult, saved: list[HardwareProfile]) -> None:
        self.session = result.session
        self.saved_profiles = saved
        self.environment_active = True
        self.current_profile = None
        self.current_dirty = False

    @property
    def log_file(self) -> Path:
        return self.store.logs_dir / "app.log"

    @property
    def session_id(self) -> str | None:
        return self.session.session_id if self.session is not None else None

    @property
    def temporary_count(self) -> int:
        return len(self.session.temporary_profiles) if self.session is not None else 0

    @property
    def current_is_saved(self) -> bool:
        return self.current_profile is not None and self.current_profile.lifetime is Lifetime.SAVED

    @property
    def has_unsaved_changes(self) -> bool:
        return self.current_is_saved and self.current_dirty

    @property
    def can_save_current(self) -> bool:
        with self._lock:
            if not self.environment_active or self.current_profile is None:
                return False
            return self.current_profile.lifetime is Lifetime.TEMPORARY or self.current_dirty

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> SessionOpenResult:
        """Start the service and a new test environment session.

        Any session left by a previous run is stale. Its temporary profiles
        expire now, and this fact is logged.
        """
        with self._lock:
            if self._logging_closed:
                raise EnvironmentStateError("The service has been closed. Create a new service to continue.")
            if self._started:
                raise EnvironmentStateError("The service is already started.")
            self._instance_lock.acquire()
            try:
                result, saved = self._open_environment_locked()
                self._commit_environment_locked(result, saved)
                self._started = True
            except Exception:
                self._instance_lock.release()
                raise
            self.startup_discarded = result.discarded
            self.startup_notes = list(result.warnings)
            if result.discarded:
                started = f" (previous session started {result.previous_started_at})" if result.previous_started_at else ""
                self.startup_notes.append(
                    f"{result.discarded} temporary profile(s) from a previous run expired at startup{started}."
                )
            self.logger.info(
                "%s %s started. Test environment active (session %s).",
                APP_NAME,
                __version__,
                shorten_session_id(result.session.session_id),
            )
            if result.discarded:
                self.logger.info(
                    "%d temporary profile(s) from a previous run expired at startup.",
                    result.discarded,
                )
            for warning in result.warnings:
                self.logger.warning("Session recovery: %s", warning)
            return result

    def close(self) -> None:
        """Stop the service for application exit. Expires temporary profiles and releases files.

        Safe to call more than once. Log handlers are closed so Windows releases
        the log file immediately.
        """
        with self._lock:
            if self._started:
                try:
                    if self.environment_active:
                        self._shutdown_locked("application close")
                except SandboxError as exc:
                    self.logger.error("Could not cleanly close the test environment: %s", exc)
                finally:
                    self._started = False
                    self._instance_lock.release()
                    self.logger.info("Service stopped.")
            if not self._logging_closed:
                self._logging_closed = True
                close_logging(self.logger)

    def _shutdown_locked(self, reason: str) -> int:
        discarded = self.store.close_session()
        self._drain_store_warnings()
        self.environment_active = False
        self.session = None
        self.current_profile = None
        self.current_dirty = False
        self.logger.info(
            "Test environment shut down (%s). %d temporary profile(s) expired.",
            reason,
            discarded,
        )
        return discarded

    def restart_environment(self) -> SessionOpenResult:
        """Start a fresh environment session. All temporary profiles expire."""
        with self._lock:
            self._require_started()
            result, saved = self._open_environment_locked()
            self._commit_environment_locked(result, saved)
            self.logger.info(
                "Test environment restarted (session %s). %d temporary profile(s) expired.",
                shorten_session_id(result.session.session_id),
                result.discarded,
            )
            return result

    def shutdown_environment(self) -> int:
        """Stop the test environment. All temporary profiles expire."""
        with self._lock:
            self._require_started()
            if not self.environment_active:
                return 0
            return self._shutdown_locked("user request")

    def start_environment(self) -> SessionOpenResult:
        """Start the environment again after a shutdown."""
        with self._lock:
            self._require_started()
            if self.environment_active:
                raise EnvironmentStateError("The test environment is already active.")
            result, saved = self._open_environment_locked()
            self._commit_environment_locked(result, saved)
            self.logger.info(
                "Test environment started (session %s). %d stale temporary profile(s) expired.",
                shorten_session_id(result.session.session_id),
                result.discarded,
            )
            return result

    # ------------------------------------------------------------------ profiles
    def generate_profile(self) -> HardwareProfile:
        """Create a new temporary profile and make it current."""
        with self._lock:
            self._require_active()
            forbidden = list(self.inventory.usable_values if self.inventory is not None else [])
            # Keep new simulated values distinct from existing saved profiles too.
            for saved_profile in self.saved_profiles:
                forbidden.extend(value for _label, value in simulated_values(saved_profile))
            # Generate first. If generation or the session write fails, the old draft stays intact.
            profile = self.generator.generate(
                lifetime=Lifetime.TEMPORARY,
                forbidden_values=forbidden,
            )
            self.session = self.store.save_temporary(profile, replace_all=True)
            self._drain_store_warnings()
            self.current_profile = profile
            self.current_dirty = False
            self.logger.info(
                "Generated temporary simulated profile '%s' (%s).",
                profile.name,
                profile.profile_id[:8],
            )
            return profile

    def rename_current(self, name: str) -> HardwareProfile:
        """Change the current profile name. Temporary edits persist for the session only."""
        with self._lock:
            self._require_active()
            current = self._require_current("rename it")
            updated = rename_profile(current, name)
            if updated.name == current.name:
                return current
            if updated.lifetime is Lifetime.TEMPORARY:
                self.session = self.store.save_temporary(updated)
                self._drain_store_warnings()
                self.current_profile = updated
                self.current_dirty = False
            else:
                self.current_profile = updated
                self.current_dirty = True
            self.logger.info("Renamed simulated profile '%s' (%s).", updated.name, updated.profile_id[:8])
            return updated

    def set_tpm_enabled(self, enabled: bool) -> HardwareProfile:
        """Enable or disable the virtual TPM plan on the current profile."""
        with self._lock:
            self._require_active()
            current = self._require_current("change its virtual TPM plan")
            new_tpm = replace(current.tpm, enabled=bool(enabled))
            if new_tpm.enabled == current.tpm.enabled:
                return current
            updated = replace(current, tpm=new_tpm, updated_at=utc_now())
            if updated.lifetime is Lifetime.TEMPORARY:
                self.session = self.store.save_temporary(updated)
                self._drain_store_warnings()
                self.current_profile = updated
                self.current_dirty = False
            else:
                self.current_profile = updated
                self.current_dirty = True
            self.logger.info(
                "Virtual TPM plan %s for simulated profile '%s' (%s).",
                "enabled" if enabled else "disabled",
                updated.name,
                updated.profile_id[:8],
            )
            return updated

    def save_current(self) -> HardwareProfile:
        """Save the current temporary profile, or save edits to a saved profile."""
        with self._lock:
            self._require_active()
            current = self._require_current("save it")
            cleaned_name = clean_name(current.name)
            name_errors = validate_name(current.name)
            if name_errors:
                raise ValidationError(" ".join(name_errors))
            now = utc_now()
            if current.lifetime is Lifetime.TEMPORARY:
                if self.store.saved_exists(current.profile_id):
                    raise StorageError("A saved profile with the same ID already exists. Generate a new profile.")
                saved = replace(current, name=cleaned_name, lifetime=Lifetime.SAVED, updated_at=now)
                self._validate_for_save(saved)
                self.store.save_saved(saved)
                try:
                    self.store.remove_temporary(current.profile_id)
                except SandboxError:
                    # Keep the library consistent: if the temporary copy cannot be removed,
                    # remove the new durable copy and report the failure.
                    try:
                        self.store.delete_saved(saved.profile_id)
                    except SandboxError:
                        pass
                    raise
                self._reload_session_locked()
                self.current_profile = saved
                self.current_dirty = False
                self._reload_saved_locked()
                self.logger.info("Saved profile '%s' (%s) to the profile library.", saved.name, saved.profile_id[:8])
                return saved

            updated = replace(current, name=cleaned_name, updated_at=now)
            self._validate_for_save(updated)
            # Back up the on-disk version first. If this fails, the saved profile is unchanged.
            backup = self.store.backup_saved(updated.profile_id, reason="edit")
            self.store.save_saved(updated)
            self._drain_store_warnings()
            self.current_profile = updated
            self.current_dirty = False
            self._reload_saved_locked()
            if backup is not None:
                self.logger.info(
                    "Updated saved profile '%s' (%s). Previous version backed up as %s.",
                    updated.name,
                    updated.profile_id[:8],
                    backup.backup_id,
                )
            else:
                self.logger.info("Updated saved profile '%s' (%s).", updated.name, updated.profile_id[:8])
            return updated

    @staticmethod
    def _validate_for_save(profile: HardwareProfile) -> None:
        errors = [issue.message for issue in validate_profile(profile) if issue.severity == "error"]
        if errors:
            raise ValidationError("The profile cannot be saved: " + " ".join(errors))

    def reset_current(self) -> str:
        """Clear the workspace's simulated profile. Saved copies in the library stay."""
        with self._lock:
            self._require_active()
            current = self.current_profile
            if current is None:
                self.logger.info("Reset workspace: no simulated profile was selected.")
                return "empty"
            if current.lifetime is Lifetime.TEMPORARY:
                self.store.remove_temporary(current.profile_id)
                self._reload_session_locked()
                outcome = "temporary_removed"
                detail = "temporary profile discarded"
            else:
                outcome = "saved_cleared"
                detail = "saved profile removed from workspace; library copy kept"
            self.current_profile = None
            self.current_dirty = False
            self.logger.info("Reset workspace: %s (%s).", detail, current.profile_id[:8])
            return outcome

    def load_saved(self, profile_id: str) -> HardwareProfile:
        """Load a saved profile into the workspace."""
        with self._lock:
            self._require_active()
            # Load and validate the saved profile first. A failed load must not discard a draft.
            profile = self.store.load_saved(profile_id)
            self._drain_store_warnings()
            current = self.current_profile
            if current is not None and current.lifetime is Lifetime.TEMPORARY:
                self.store.remove_temporary(current.profile_id)
                self._reload_session_locked()
                self.logger.info("Temporary draft expired when a saved profile was loaded.")
            self.current_profile = profile
            self.current_dirty = False
            self.logger.info("Loaded saved profile '%s' (%s) into workspace.", profile.name, profile.profile_id[:8])
            return profile

    def purge_temporary_profiles(self) -> int:
        """Expire all temporary profiles now. Saved profiles are not changed."""
        with self._lock:
            self._require_started()
            count = self.store.clear_temporary()
            self._drain_store_warnings()
            self._reload_session_locked()
            if self.current_profile is not None and self.current_profile.lifetime is Lifetime.TEMPORARY:
                self.current_profile = None
                self.current_dirty = False
            self.logger.info("Cleaner expired %d temporary sandbox profile(s).", count)
            return count

    def delete_saved(self, profile_id: str) -> bool:
        """Delete a durable profile from the library."""
        with self._lock:
            self._require_started()
            try:
                canonical = str(uuid.UUID(str(profile_id)))
            except (ValueError, AttributeError, TypeError) as exc:
                raise ValidationError("Saved profile ID is not valid.") from exc
            backup = self.store.backup_saved(canonical, reason="delete")
            deleted = self.store.delete_saved(canonical)
            self._drain_store_warnings()
            if not deleted:
                return False
            if (
                self.current_profile is not None
                and self.current_profile.lifetime is Lifetime.SAVED
                and self.current_profile.profile_id == canonical
            ):
                self.current_profile = None
                self.current_dirty = False
            self._reload_saved_locked()
            if backup is not None:
                self.logger.info("Deleted saved profile (%s). Backup kept as %s.", canonical[:8], backup.backup_id)
            else:
                self.logger.info("Deleted saved profile (%s).", canonical[:8])
            return True

    def list_profile_backups(self) -> list[ProfileBackupRecord]:
        """Return automatic backups of saved profiles, newest first."""
        with self._lock:
            self._require_started()
            backups = self.store.list_profile_backups()
            self._drain_store_warnings()
            return backups

    @property
    def backup_policy(self) -> BackupPolicy:
        return self.store.backup_policy

    @property
    def backup_encryption_enabled(self) -> bool:
        return bool(self.store.settings.encrypt_backups)

    def update_backup_encryption(self, enabled: bool) -> None:
        """Save the optional Windows DPAPI backup-encryption setting."""
        with self._lock:
            self._require_started()
            try:
                self.store.update_backup_encryption(bool(enabled))
            except SandboxError:
                self._drain_store_warnings()
                raise
            self.logger.info("Backup encryption set to %s for new backups.", "on" if enabled else "off")

    def update_backup_policy(
        self,
        *,
        max_age_days: float,
        max_backups: int,
        max_total_mb: float,
    ) -> int:
        """Change backup retention limits, save them, and prune expired backups."""
        try:
            policy = BackupPolicy(
                max_age_days=float(max_age_days),
                max_backups=int(max_backups),
                max_total_mb=float(max_total_mb),
            )
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "Backup settings must be zero or positive numbers. 0 means no limit for that setting."
            ) from exc
        if int(max_backups) != max_backups:
            raise ValidationError("Maximum backup count must be a whole number.")
        with self._lock:
            self._require_started()
            try:
                self.store.update_backup_policy(policy)
            except SandboxError:
                self._drain_store_warnings()
                raise
            removed = self.store.prune_profile_backups()
            self._drain_store_warnings()
            self.logger.info(
                "Backup policy updated: max_age_days=%s, max_backups=%s, max_total_mb=%s. Removed %d expired backup(s).",
                policy.max_age_days,
                policy.max_backups,
                policy.max_total_mb,
                removed,
            )
        # Call the cleaner after releasing the service lock to avoid lock-order
        # inversion with cleaner jobs, which can call sandbox-service methods.
        cleaner_removed = self._prune_cleaner_backups(policy)
        return removed + cleaner_removed

    def prune_profile_backups(self) -> int:
        """Apply the active retention policy now. Returns the count removed."""
        with self._lock:
            self._require_started()
            removed = self.store.prune_profile_backups()
            self._drain_store_warnings()
            policy = self.store.backup_policy
            if removed:
                self.logger.info("Removed %d expired saved-profile backup(s).", removed)
        cleaner_removed = self._prune_cleaner_backups(policy)
        return removed + cleaner_removed

    def _prune_cleaner_backups(self, policy: BackupPolicy) -> int:
        """Apply the same retention policy to cleaner backups when a cleaner is attached."""
        cleaner = self.cleaner
        if cleaner is None:
            return 0
        try:
            removed = cleaner.prune_backups(policy)
        except Exception:
            self.logger.exception("Could not prune cleaner backups.")
            return 0
        if removed:
            self.logger.info("Removed %d expired cleaner backup(s).", removed)
        return removed

    def verify_profile_backups(self) -> BackupIntegrityReport:
        """Check all saved-profile backups for checksum and format integrity."""
        with self._lock:
            self._require_started()
            report = self.store.verify_profile_backups()
            self._drain_store_warnings()
            self.logger.info(
                "Saved-profile backup integrity: %d verified, %d legacy, %d failed.",
                report.verified,
                report.legacy,
                report.failed,
            )
            return report

    def delete_profile_backup(self, backup_id: str) -> bool:
        """Remove one saved-profile backup permanently."""
        with self._lock:
            self._require_started()
            deleted = self.store.delete_profile_backup(backup_id)
            self._drain_store_warnings()
            if deleted:
                self.logger.info("Deleted saved-profile backup %s.", backup_id)
            return deleted

    def restore_profile_backup(self, backup_id: str | None = None) -> HardwareProfile:
        """Restore the newest saved-profile backup, or a selected one.

        If the restored profile is open in the workspace, the workspace shows
        the restored version with no unsaved changes.
        """
        with self._lock:
            self._require_started()
            profile = self.store.restore_profile_backup(backup_id)
            self._drain_store_warnings()
            self._reload_saved_locked()
            if (
                self.current_profile is not None
                and self.current_profile.lifetime is Lifetime.SAVED
                and self.current_profile.profile_id == profile.profile_id
            ):
                self.current_profile = profile
                self.current_dirty = False
            self.logger.info("Restored saved profile '%s' (%s) from backup.", profile.name, profile.profile_id[:8])
            return profile

    # ------------------------------------------------------------------ export
    def export_bundle(self, target_dir: Path | str, profile_id: str | None = None) -> list[Path]:
        """Export a bundle. With no profile_id, export the workspace profile."""
        with self._lock:
            self._require_started()
            if profile_id is None:
                profile = self._require_current("export it")
                if self.current_dirty:
                    errors = [issue.message for issue in validate_profile(profile) if issue.severity == "error"]
                    if errors:
                        raise ValidationError("The profile cannot be exported: " + " ".join(errors))
            else:
                profile = self.store.load_saved(profile_id)
                self._drain_store_warnings()
            paths = export_bundle(profile, target_dir)
            self.logger.info(
                "Exported VM bundle for profile '%s' (%s) to '%s'.",
                profile.name,
                profile.profile_id[:8],
                Path(target_dir).name or str(target_dir),
            )
            return paths

    # ------------------------------------------------------------------ system checks
    def refresh_inventory(self) -> PhysicalSnapshot:
        """Read physical identifiers. Runs outside the state lock."""
        try:
            snapshot = self.inventory_provider.collect()
        except Exception as exc:
            self.logger.exception("Inventory provider raised an unexpected error.")
            snapshot = unavailable_snapshot(f"Physical inventory failed: {type(exc).__name__}")
        with self._lock:
            self.inventory = snapshot
        available = sum(1 for row in snapshot.rows if row.available)
        unavailable = len(snapshot.rows) - available
        self.logger.info(
            "Physical inventory refreshed: health=%s, available=%d, unavailable=%d, errors=%d%s.",
            snapshot.health,
            available,
            unavailable,
            len(snapshot.errors),
            ", mock data" if snapshot.mock else "",
        )
        for error in snapshot.errors[:5]:
            self.logger.warning("Physical inventory provider: %s", error)
        return snapshot

    def refresh_capabilities(self) -> HostCapabilities:
        """Read host capability facts. Runs outside the state lock."""
        try:
            host = self.capability_provider.collect()
        except Exception as exc:
            self.logger.exception("Capability provider raised an unexpected error.")
            host = HostCapabilities(
                collected_at=utc_now(),
                is_windows=sys.platform == "win32",
                is_64bit=True,
                powershell_available=False,
                is_admin=False,
                os_caption=platform.platform(),
                os_version="",
                build="",
                architecture="",
                edition_id="",
                hypervisor_present=False,
                hyperv_service="Unknown",
                virtualization_firmware_enabled=None,
                slat_supported=None,
                errors=(f"Host capability check failed: {type(exc).__name__}",),
            )
        with self._lock:
            self.capabilities = host
        self.logger.info("Host capabilities refreshed: %s%s.", host.summary, " (mock host)" if host.mock else "")
        for error in host.errors[:5]:
            self.logger.warning("Host capability provider: %s", error)
        return host

    def compatibility_checks(self) -> list[CheckResult]:
        """Return the current compatibility report."""
        with self._lock:
            return build_compatibility_report(self.capabilities, self.inventory, self.current_profile)

    # ------------------------------------------------------------------ diagnostics
    def diagnostics_report(self) -> str:
        """Build a plain-text report. It never contains raw physical identifier values."""
        with self._lock:
            checks = build_compatibility_report(self.capabilities, self.inventory, self.current_profile)
            counts = summarize_checks(checks)
            status, label = overall_status(checks)
            lines: list[str] = [
                f"{APP_NAME} {__version__} - diagnostic report",
                f"Generated (UTC): {utc_now()}",
                f"Build mode: {'frozen executable' if getattr(sys, 'frozen', False) else 'Python source'}",
                f"Runtime: Python {platform.python_version()} on {platform.platform()}",
                f"Data directory: {self.data_dir}",
                f"Log file: {self.log_file}",
                "",
                "[Test environment]",
                f"Service started: {'yes' if self._started else 'no'}",
                f"State: {'active' if self.environment_active else 'stopped'}",
                f"Session: {self.session.session_id if self.session else 'none'}",
                f"Temporary profiles pending expiry: {self.temporary_count}",
            ]
            if self.current_profile is None:
                lines.append("Current profile: none")
            else:
                lines.append(
                    f"Current profile: {self.current_profile.name} "
                    f"[{self.current_profile.lifetime.value}] "
                    f"id={self.current_profile.profile_id}"
                    + (" (unsaved changes)" if self.current_dirty else "")
                )
            profile_backups = self.store.list_profile_backups()
            integrity = self.store.verify_profile_backups()
            self._drain_store_warnings()
            policy = self.store.backup_policy

            def limit_text(value: float, suffix: str) -> str:
                return "unlimited" if value <= 0 else f"{value:g}{suffix}"

            passphrase_ok, passphrase_state = backup_encryption_self_test()
            passphrase_text = (
                f"available (self-test {passphrase_state})"
                if passphrase_encryption_available()
                else "unavailable"
            )
            lines.extend(
                [
                    "",
                    "[Storage]",
                    f"Saved profiles: {len(self.saved_profiles)}",
                    f"Profile folder: {self.store.profiles_dir}",
                    f"Saved-profile backups: {len(profile_backups)}",
                    f"Profile backup folder: {self.store.profile_backups_dir}",
                    "Profile backup policy: "
                    f"age {limit_text(policy.max_age_days, ' day(s)')}, "
                    f"count {limit_text(policy.max_backups, '')}, "
                    f"size {limit_text(policy.max_total_mb, ' MB')}",
                    f"Profile backup encryption: {'on (Windows DPAPI)' if self.store.settings.encrypt_backups else 'off'}",
                    f"Passphrase backup encryption: {passphrase_text}"
                    + ("" if passphrase_ok or not passphrase_encryption_available() else " (self-test FAILED)"),
                    f"Profile backup storage: {format_bytes(integrity.total_bytes)} "
                    f"({integrity.verified} verified, {integrity.legacy} legacy, {integrity.failed} failed)",
                    f"Startup session recovery: {self.startup_discarded} temporary profile(s) expired"
                    + (f"; {len(self.startup_notes)} note(s)" if self.startup_notes else ""),
                    "",
                    "[Physical inventory]",
                ]
            )
            if self.inventory is None:
                lines.append("Not collected yet.")
            else:
                inv = self.inventory
                available = sum(1 for row in inv.rows if row.available)
                lines.extend(
                    [
                        f"Source: {'mock data (development mode)' if inv.mock else 'Windows CIM/WMI (read-only)'}",
                        f"Collected (UTC): {inv.collected_at}",
                        f"Health: {inv.health}",
                        f"Rows: {len(inv.rows)} total, {available} available, {len(inv.rows) - available} unavailable",
                        f"Provider errors: {len(inv.errors)}",
                    ]
                )
                for error in inv.errors[:5]:
                    lines.append(f"  - {error}")
            lines.append("")
            lines.append("[Host capabilities]")
            if self.capabilities is None:
                lines.append("Not collected yet.")
            else:
                host = self.capabilities
                lines.extend(
                    [
                        f"Source: {'mock host (development mode)' if host.mock else 'Windows read-only queries'}",
                        f"Collected (UTC): {host.collected_at}",
                        f"OS: {host.os_display}",
                        f"Edition ID: {host.edition_id or 'unknown'}",
                        f"64-bit OS: {'yes' if host.is_64bit else 'no'}",
                        f"PowerShell available: {'yes' if host.powershell_available else 'no'}",
                        f"Administrator: {'yes' if host.is_admin else 'no'}",
                        f"Hyper-V service: {host.hyperv_service}",
                        "Hyper-V required cmdlets missing: "
                        + (
                            "not checked"
                            if host.hyperv_cmdlets_missing is None
                            else (", ".join(host.hyperv_cmdlets_missing) or "none")
                        ),
                        f"Hypervisor present: {'yes' if host.hypervisor_present else 'no'}",
                        f"Virtualization firmware enabled: {_tri(host.virtualization_firmware_enabled)}",
                        f"SLAT supported: {_tri(host.slat_supported)}",
                        f"vTPM plan can run on this host now: {'yes' if host.vtpm_host_ready else 'no'}",
                        f"vTPM readiness detail: {vtpm_readiness_reason(host)}",
                        f"Provider errors: {len(host.errors)}",
                    ]
                )
                for error in host.errors[:5]:
                    lines.append(f"  - {error}")
            lines.extend(
                [
                    "",
                    "[Compatibility summary]",
                    f"Overall: {status} ({label})",
                    f"PASS={counts.get('PASS', 0)} WARN={counts.get('WARN', 0)} "
                    f"FAIL={counts.get('FAIL', 0)} INFO={counts.get('INFO', 0)}",
                ]
            )
            for check in checks:
                lines.append(f"  {check.status:<4} [{check.area}] {check.title}: {check.detail}")
            if self.cleaner is not None:
                lines.extend(["", "[Game Cleaner]", self.cleaner.diagnostics_report().rstrip("\n")])
            lines.extend(
                [
                    "",
                    "[Notes]",
                    "Raw physical identifiers and simulated values are intentionally omitted from this report.",
                    "The app only reads host data. Exported VM bundles are optional and run only when you start them.",
                ]
            )
            return "\n".join(lines) + "\n"

    def save_diagnostics_report(self, path: Path | str) -> Path:
        """Write the current diagnostic report to a user-chosen file."""
        target = Path(path).expanduser()
        try:
            atomic_write_text(target, self.diagnostics_report())
        except SandboxError:
            raise
        except OSError as exc:
            raise StorageError(f"Could not save the diagnostic report: {exc}") from exc
        self.logger.info("Saved diagnostic report to '%s'.", target.name)
        return target


def _tri(value: bool | None) -> str:
    if value is None:
        return "unknown"
    return "yes" if value else "no"


def build_mock_service(data_dir: Path | str, *, hyperv_service: str = "NotInstalled") -> SandboxService:
    """Create a service backed by deterministic mock providers (tests and demos)."""
    return SandboxService(
        data_dir,
        inventory_provider=MockInventoryProvider(),
        capability_provider=MockCapabilityProvider(hyperv_service=hyperv_service),
        generator=ProfileGenerator(),
    )


__all__ = ["SandboxService", "build_mock_service", "ProviderError", "SandboxError"]
