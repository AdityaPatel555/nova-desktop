"""Built-in M3 tool registration factory."""

from __future__ import annotations

from nova.tools.file_tools import build_file_tools
from nova.tools.git_tools import build_git_tools
from nova.tools.project_tools import build_project_tools
from nova.tools.registry import TypedToolRegistry
from nova.tools.system_tools import build_system_tools
from nova.tools.workspace_tools import build_workspace_tools


def create_default_tool_registry() -> TypedToolRegistry:
    """Create and populate the default M3 typed tool registry."""
    registry = TypedToolRegistry()
    for tool in (
        *build_workspace_tools(),
        *build_file_tools(),
        *build_git_tools(),
        *build_project_tools(),
        *build_system_tools(),
    ):
        registry.register(tool)
    return registry
