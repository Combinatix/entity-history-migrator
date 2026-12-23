"""Constants for Entity History Migrator."""

import json
from pathlib import Path

from homeassistant.const import Platform

DOMAIN = "entity_history_migrator"
VERSION = json.loads(Path(__file__).with_name("manifest.json").read_text(encoding="utf-8"))["version"]

PLATFORMS = [Platform.SENSOR, Platform.BUTTON, Platform.BINARY_SENSOR]

TIMELINE_SCHEMA_VERSION = 1
TIMELINE_STORAGE_VERSION = TIMELINE_SCHEMA_VERSION
TIMELINE_STORAGE_KEY = f"{DOMAIN}.timeline"
MONITORING_STORAGE_KEY = f"{DOMAIN}.monitoring"
MONITORING_SCHEMA_VERSION = 1
MONITORING_STORAGE_VERSION = MONITORING_SCHEMA_VERSION
MONITORING_HEARTBEAT_SECONDS = 60

JOURNAL_SCHEMA_VERSION = 5
JOURNAL_STORAGE_VERSION = JOURNAL_SCHEMA_VERSION
JOURNAL_STORAGE_KEY = f"{DOMAIN}.journal"
JOURNAL_SCHEMA = "timeline-processing-v5"
ORPHANIC_SCHEMA_VERSION = 1
ORPHANIC_STORAGE_KEY = f"{DOMAIN}.orphanic"
LEDGER_SCHEMA_VERSION = 2

STATUS_HANDLED = "handled"
STATUS_PENDING = "pending"
STATUS_ANALYZING = "analyzing"
STATUS_RETRY = "retry"
STATUS_READY = "ready"
STATUS_MIGRATING = "migrating"
STATUS_COMPLETED = "completed"
STATUS_CONFLICT = "conflict"
STATUS_NO_SOURCE = "no_source"
STATUS_FAILED = "failed"
STATUS_SUPERSEDED = "superseded"
STATUS_APPROVED_MERGE = "approved_merge"
STATUS_APPROVED_DELETE = "approved_delete"
STATUS_APPROVED_CUSTOM_TARGET = "approved_custom_target"
STATUS_IGNORED = "ignored"

CONF_BACKEND_TYPE = "backend_type"
CONF_BACKEND_CONFIG = "backend_config"
BACKEND_INFLUXDB = "influxdb"  # legacy 0.6.0 config value
BACKEND_INFLUXDB_FLUX = "influxdb_flux"

CONF_MIGRATION_DELAY = "migration_delay_seconds"
CONF_TRACE_LOG_ENABLED = "trace_log_enabled"
CONF_CREATE_DELETION_REPAIR = "create_deletion_repair"

DEFAULT_MIGRATION_DELAY = 60
DEFAULT_TRACE_LOG_ENABLED = False
DEFAULT_CREATE_DELETION_REPAIR = False

INTER_JOB_DELAY = 1
WORKER_POLL_INTERVAL = 5
# Short polling is confined to the explicitly invoked live E2E run.
E2E_POLL_INTERVAL = 0.1
E2E_SETTLING_DELAY = 1
E2E_RAPID_SETTLING_DELAY = 2
MIGRATION_TIMEOUT = 180


RETRY_BASE_SECONDS = 30
RETRY_MAX_SECONDS = 300

TRACE_LOG_FILENAME = "entity_history_migrator.log"
TRACE_LOG_MAX_BYTES = 2 * 1024 * 1024
