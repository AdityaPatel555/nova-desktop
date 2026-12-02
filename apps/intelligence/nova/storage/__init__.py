"""Encrypted persistence layer backed by SQLCipher and Windows DPAPI."""

from nova.storage.agent_ledger import AgentLedgerRepository, TaskNotFoundError

__all__ = ["AgentLedgerRepository", "TaskNotFoundError"]
