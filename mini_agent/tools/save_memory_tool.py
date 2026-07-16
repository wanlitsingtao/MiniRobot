"""Save Memory Tool - Let agent actively persist conversation memory.

This tool allows the agent to:
- Save conversation summaries at the end of sessions
- Update user information and project details
- Add new entities and relations to the memory store
- Ensure cross-session memory persistence is maintained
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .base import Tool, ToolResult


class SaveConversationSummaryTool(Tool):
    """Tool for saving conversation summaries to persistent memory.

    The agent should use this tool at the end of important conversations
    to ensure the next session remembers what was discussed.
    """

    def __init__(self, memory_dir: str = "memory_data"):
        """Initialize the save memory tool.

        Args:
            memory_dir: Directory where memory files are stored
        """
        self.memory_dir = Path(memory_dir)

    @property
    def name(self) -> str:
        return "save_conversation_summary"

    @property
    def description(self) -> str:
        return (
            "Save a summary of the current conversation to persistent memory. "
            "Use this at the end of an important conversation or when the user says goodbye/exit. "
            "This ensures the NEXT session will remember what was discussed. "
            "Provide a concise summary and key points that will be useful for future sessions."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "A brief one-line summary of this conversation session (e.g., 'Implemented login feature' or 'Discussed project architecture')",
                },
                "key_points": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Array of key discussion points, decisions, and outcomes from this session. Each point should be a concise statement.",
                },
            },
            "required": ["summary", "key_points"],
        }

    def _load_json_memory(self, file_path: Path) -> dict:
        """Load existing JSON memory data."""
        if file_path.exists():
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return {"version": "1.0", "conversations": []}

    def _save_json_memory(self, file_path: Path, data: dict):
        """Save JSON memory data."""
        file_path.parent.mkdir(parents=True, exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    async def execute(self, summary: str, key_points: list) -> ToolResult:
        """Save a conversation summary to persistent memory.

        Args:
            summary: Brief one-line summary of the session
            key_points: Array of key discussion points

        Returns:
            ToolResult with success status
        """
        try:
            # Determine the memory file path
            memory_file = self.memory_dir / "conversation_history.json"

            # Load existing memory
            data = self._load_json_memory(memory_file)

            # Add new conversation record
            conversations = data.get("conversations", [])
            new_session = {
                "session_id": f"session-{len(conversations) + 1}",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "summary": summary,
                "key_points": key_points,
            }
            conversations.append(new_session)
            data["conversations"] = conversations
            data["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")

            # Save back
            self._save_json_memory(memory_file, data)

            # Also update the markdown memory file
            self._update_markdown_memory(summary, key_points)

            return ToolResult(
                success=True,
                content=f"✅ Conversation summary saved to persistent memory!\n"
                        f"   Session: {new_session['session_id']}\n"
                        f"   Summary: {summary}\n"
                        f"   Key points: {len(key_points)} items recorded\n"
                        f"   Next session will automatically load this memory.",
            )

        except Exception as e:
            return ToolResult(
                success=False,
                content="",
                error=f"Failed to save conversation summary: {str(e)}",
            )

    def _update_markdown_memory(self, summary: str, key_points: list):
        """Update the markdown memory file with new session info."""
        md_file = self.memory_dir.parent / "conversation_memory.md"
        if not md_file.exists():
            return

        try:
            content = md_file.read_text(encoding="utf-8")
            
            # Update the last updated timestamp
            from datetime import datetime
            import re
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            content = re.sub(
                r"> 最后更新：.*",
                f"> 最后更新：{now}",
                content
            )

            # Add new session to conversation history section
            new_session_block = (
                f"\n### 会话{len(self._count_sessions(content)) + 1}：{summary}\n"
                f"- {now}\n"
            )
            for point in key_points:
                new_session_block += f"- {point}\n"

            # Insert before the last horizontal rule and TODO section
            insert_pos = content.rfind("---")
            if insert_pos > 0:
                content = content[:insert_pos] + new_session_block + "\n---" + content[insert_pos + 3:]

            md_file.write_text(content, encoding="utf-8")
        except Exception:
            pass  # Non-critical, ignore markdown update errors

    def _count_sessions(self, content: str) -> list:
        """Count existing session entries in markdown."""
        import re
        return re.findall(r"### 会话\d+", content)


class UpdateMemoryEntityTool(Tool):
    """Tool for updating entities in the persistent memory store.

    The agent can use this to add new files, projects, or other entities
    that should be remembered across sessions.
    """

    def __init__(self, memory_dir: str = "memory_data"):
        self.memory_dir = Path(memory_dir)

    @property
    def name(self) -> str:
        return "update_memory_entities"

    @property
    def description(self) -> str:
        return (
            "Add or update entities in persistent memory. "
            "Use this to record new files, projects, directories, or other important items "
            "that should be remembered in future sessions. "
            "Each entity has a name, type, and list of observations."
        )

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "entities": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "description": "Entity name (e.g., 'my_project/app.py')"},
                            "entity_type": {"type": "string", "description": "Entity type (e.g., 'file', 'project', 'directory', 'config')"},
                            "observations": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Key observations about this entity",
                            },
                        },
                        "required": ["name", "entity_type", "observations"],
                    },
                },
            },
            "required": ["entities"],
        }

    async def execute(self, entities: list) -> ToolResult:
        """Add or update entities in persistent memory.

        Args:
            entities: List of entity dicts with name, entity_type, observations

        Returns:
            ToolResult with success status
        """
        try:
            memory_file = self.memory_dir / "conversation_history.json"
            
            # Load existing memory
            data = {}
            if memory_file.exists():
                try:
                    with open(memory_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except (json.JSONDecodeError, IOError):
                    data = {"version": "1.0", "entities": []}

            if "entities" not in data:
                data["entities"] = []

            # Add or update entities
            existing_names = {e["name"] for e in data["entities"]}
            added_count = 0
            updated_count = 0

            for entity in entities:
                if entity["name"] in existing_names:
                    # Update existing entity
                    for existing in data["entities"]:
                        if existing["name"] == entity["name"]:
                            # Merge observations (avoid duplicates)
                            existing_obs = set(existing.get("observations", []))
                            new_obs = set(entity.get("observations", []))
                            merged = list(existing_obs | new_obs)
                            existing["observations"] = merged
                            if entity.get("entity_type"):
                                existing["type"] = entity["entity_type"]
                            updated_count += 1
                            break
                else:
                    # Add new entity
                    data["entities"].append({
                        "name": entity["name"],
                        "type": entity.get("entity_type", "unknown"),
                        "observations": entity.get("observations", []),
                    })
                    added_count += 1

            data["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")

            # Save back
            self.memory_dir.mkdir(parents=True, exist_ok=True)
            with open(memory_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            return ToolResult(
                success=True,
                content=f"✅ Memory entities updated: {added_count} added, {updated_count} updated",
            )

        except Exception as e:
            return ToolResult(
                success=False,
                content="",
                error=f"Failed to update memory entities: {str(e)}",
            )
