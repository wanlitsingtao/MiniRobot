"""
Memory Loader Module - Auto-load conversation memory at startup.

This module provides functions to load, parse, and inject conversation memory
into the system prompt, enabling cross-session memory persistence.

Memory Sources (searched in priority order):
  1. memory_data/conversation_history.json  - Structured JSON memory
  2. conversation_memory.md                 - Human-readable Markdown memory
  3. memory_data/memory.jsonl               - JSONL format memory (legacy)
"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional


# ─── Color constants ──────────────────────────────────────────────────────────

class Colors:
    """Terminal color definitions"""
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    BRIGHT_CYAN = "\033[96m"
    BRIGHT_YELLOW = "\033[93m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_MAGENTA = "\033[95m"
    RED = "\033[31m"


# ─── Memory File Discovery ────────────────────────────────────────────────────

def find_memory_files(workspace_dir: str) -> dict:
    """Find all available memory files in the workspace.

    Args:
        workspace_dir: The workspace directory to search in

    Returns:
        Dictionary with memory file paths (keyed by type)
    """
    ws = Path(workspace_dir)
    memory_dir = ws / "memory_data"

    files = {}

    # Priority 1: JSON structured memory
    json_path = memory_dir / "conversation_history.json"
    if json_path.exists():
        files["json"] = str(json_path)

    # Priority 2: Markdown memory archive
    md_path = ws / "conversation_memory.md"
    if md_path.exists():
        files["markdown"] = str(md_path)

    # Priority 3: Legacy JSONL memory
    jsonl_path = memory_dir / "memory.jsonl"
    if jsonl_path.exists():
        files["jsonl"] = str(jsonl_path)

    return files


# ─── Memory Loaders ───────────────────────────────────────────────────────────

def load_json_memory(file_path: str) -> Optional[dict]:
    """Load structured memory from JSON file.

    Args:
        file_path: Path to the JSON memory file

    Returns:
        Parsed dictionary or None if failed
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data
    except (json.JSONDecodeError, IOError) as e:
        print(f"  {Colors.YELLOW}⚠️  Failed to parse JSON memory: {e}{Colors.RESET}")
        return None


def load_markdown_memory(file_path: str) -> Optional[str]:
    """Load raw content from Markdown memory file.

    Args:
        file_path: Path to the Markdown memory file

    Returns:
        Raw markdown content or None if failed
    """
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
        return content
    except IOError as e:
        print(f"  {Colors.YELLOW}⚠️  Failed to read markdown memory: {e}{Colors.RESET}")
        return None


def load_jsonl_memory(file_path: str) -> Optional[list]:
    """Load memory entries from JSONL file (legacy format).

    Args:
        file_path: Path to the JSONL memory file

    Returns:
        List of parsed entries or None if failed
    """
    try:
        entries = []
        with open(file_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return entries if entries else None
    except IOError as e:
        print(f"  {Colors.YELLOW}⚠️  Failed to read JSONL memory: {e}{Colors.RESET}")
        return None


# ─── Memory Formatter ─────────────────────────────────────────────────────────

# ─── Memory Limits (prevent context overflow) ──────────────────────────────
MAX_CONVERSATIONS = 20       # Max number of conversation summaries to include
MAX_ENTITIES = 35            # Max number of entities to include
MAX_OBSERVATIONS_PER_ENTITY = 1  # Max observations per entity
MAX_KEY_POINTS_PER_CONV = 3  # Max key points per conversation
MAX_TOTAL_CHARS = 18000      # Hard limit on total output characters (~4500 tokens)


def format_memory_prompt(data: dict) -> str:
    """Format structured JSON memory into a concise system prompt section.

    With built-in limits to prevent context window overflow.

    Args:
        data: Parsed JSON memory data

    Returns:
        Formatted memory section string for system prompt
    """
    lines = []
    lines.append("📋 === CROSS-SESSION MEMORY (Auto-loaded) ===")
    lines.append(f"📅 Last Updated: {data.get('last_updated', 'unknown')}")
    lines.append("")

    # User info
    user = data.get("user", {})
    if user:
        lines.append(f"👤 User: {user.get('name', 'Unknown')} ({user.get('nickname', '')})")
        lines.append(f"   Role: {user.get('role', 'N/A')}")
        lines.append("")

    # Projects
    projects = user.get("projects", [])
    if projects:
        lines.append("📂 Known Projects:")
        for proj in projects[:10]:  # Limit projects
            lines.append(f"   • {proj}")
        lines.append("")

    # Conversation summaries (with limits)
    conversations = data.get("conversations", [])
    if conversations:
        # Deduplicate by summary
        seen = set()
        unique_convs = []
        for conv in conversations:
            s = conv.get('summary', '')
            if s not in seen:
                seen.add(s)
                unique_convs.append(conv)
        # Keep most recent within limit
        if len(unique_convs) > MAX_CONVERSATIONS:
            unique_convs = unique_convs[-MAX_CONVERSATIONS:]

        lines.append(f"💬 Previous Session Summaries ({len(unique_convs)} of {len(conversations)}):")
        for conv in unique_convs:
            lines.append(f"   [{conv.get('date', '?')}] {conv.get('summary', '')}")
            for point in conv.get("key_points", [])[:MAX_KEY_POINTS_PER_CONV]:
                # Handle both string and dict key_points
                if isinstance(point, dict):
                    point = point.get('key', str(point))
                lines.append(f"      • {point}")
        lines.append("")

    # User priorities
    requirements = data.get("user_requirements", {})
    priorities = requirements.get("priorities", [])
    if priorities:
        lines.append("🎯 User Priorities:")
        for p in priorities[:8]:  # Limit priorities
            lines.append(f"   [{p.get('priority', '')}] {p.get('requirement', '')}")
            lines.append(f"      {p.get('description', '')}")
        lines.append("")

    # Unfinished tasks
    unfinished = data.get("unfinished_tasks", [])
    if unfinished:
        lines.append("📝 Unfinished Tasks:")
        for task in unfinished[:15]:  # Limit tasks
            lines.append(f"   ☐ {task}")
        lines.append("")

    # Entities from knowledge graph (with limits)
    entities = data.get("entities", [])
    if entities:
        # Deduplicate by name
        seen_names = set()
        unique_entities = []
        for entity in entities:
            name = entity.get('name', '')
            if name not in seen_names:
                seen_names.add(name)
                unique_entities.append(entity)

        if len(unique_entities) > MAX_ENTITIES:
            unique_entities = unique_entities[-MAX_ENTITIES:]

        lines.append(f"🏗️  Known Entities ({len(unique_entities)}):")
        for entity in unique_entities:
            lines.append(f"   📌 {entity.get('name', '')} ({entity.get('type', '')})")
            for obs in entity.get("observations", [])[:MAX_OBSERVATIONS_PER_ENTITY]:
                lines.append(f"      • {obs}")
        lines.append("")

    lines.append("📋 === END OF MEMORY ===")

    result = "\n".join(lines)

    # Hard character limit to prevent context overflow
    if len(result) > MAX_TOTAL_CHARS:
        # Truncate intelligently: keep user info + priorities + tasks,
        # trim conversations and entities
        truncated = "\n".join(lines[:len(lines)-10])  # Rough trim
        truncated += f"\n\n   ... (truncated to {MAX_TOTAL_CHARS} chars, full memory in file)"
        truncated += "\n📋 === END OF MEMORY ==="
        return truncated[:MAX_TOTAL_CHARS]

    return result


# ─── Main Loader ──────────────────────────────────────────────────────────────

def load_memory(workspace_dir: str) -> Optional[str]:
    """Main entry point: Load and format conversation memory.

    Searches for memory files in the workspace in priority order
    and returns a formatted memory section for the system prompt.

    Args:
        workspace_dir: The workspace directory

    Returns:
        Formatted memory prompt string, or None if no memory found
    """
    ws = Path(workspace_dir)
    memory_indicator = ws / ".memory_loaded"

    print(f"\n{Colors.BRIGHT_CYAN}🔍 Checking for previous session memory...{Colors.RESET}")

    # Find memory files
    memory_files = find_memory_files(str(ws))

    if not memory_files:
        print(f"  {Colors.YELLOW}ℹ️  No memory files found. Starting fresh session.{Colors.RESET}")
        return None

    # Priority 1: JSON structured memory (most complete)
    if "json" in memory_files:
        print(f"  {Colors.DIM}Found: {memory_files['json']}{Colors.RESET}")
        data = load_json_memory(memory_files["json"])
        if data:
            formatted = format_memory_prompt(data)
            # Mark that memory was loaded
            _mark_memory_loaded(memory_indicator)
            print(f"  {Colors.GREEN}✅ Loaded structured memory ({len(data.get('conversations', []))} sessions){Colors.RESET}")
            return formatted

    # Priority 2: Markdown memory (fallback)
    if "markdown" in memory_files:
        print(f"  {Colors.DIM}Found: {memory_files['markdown']}{Colors.RESET}")
        content = load_markdown_memory(memory_files["markdown"])
        if content:
            # Extract key sections from markdown
            memory_prompt = _extract_markdown_memory_section(content)
            _mark_memory_loaded(memory_indicator)
            print(f"  {Colors.GREEN}✅ Loaded markdown memory{Colors.RESET}")
            return memory_prompt

    # Priority 3: JSONL legacy memory
    if "jsonl" in memory_files:
        print(f"  {Colors.DIM}Found: {memory_files['jsonl']}{Colors.RESET}")
        entries = load_jsonl_memory(memory_files["jsonl"])
        if entries:
            memory_prompt = _format_jsonl_memory(entries)
            _mark_memory_loaded(memory_indicator)
            print(f"  {Colors.GREEN}✅ Loaded legacy memory ({len(entries)} entries){Colors.RESET}")
            return memory_prompt

    print(f"  {Colors.YELLOW}ℹ️  Memory files found but could not be parsed.{Colors.RESET}")
    return None


# ─── Helper Functions ─────────────────────────────────────────────────────────

def _mark_memory_loaded(indicator_file: Path):
    """Mark that memory has been loaded for this session."""
    try:
        with open(indicator_file, "w", encoding="utf-8") as f:
            json.dump({
                "loaded_at": datetime.now().isoformat(),
                "version": "1.0"
            }, f)
    except IOError:
        pass  # Non-critical, ignore


def _extract_markdown_memory_section(content: str) -> str:
    """Extract key sections from markdown memory for the prompt.

    Args:
        content: Raw markdown content

    Returns:
        Concise memory section string
    """
    lines = content.split("\n")
    sections = []
    current_section = []
    in_code_block = False
    captured = False

    # Extract: User Info, Project Info, User Requirements, Unfinished Tasks
    key_headers = [
        "用户信息", "User Info",
        "项目", "Project",
        "用户需求", "User Requirements",
        "待办", "Unfinished",
        "对话历史", "Conversation History",
        "版本演进", "Version",
    ]

    for line in lines:
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue

        # Check if this is a section header we want
        stripped = line.strip()
        if stripped.startswith("## ") or stripped.startswith("### "):
            # Check if this header matches our key sections
            if any(kw in stripped for kw in key_headers):
                captured = True
                current_section = [stripped]
                continue
            else:
                if captured:
                    # End of relevant section, add to results
                    sections.extend(current_section)
                    sections.append("")
                    captured = False
                    current_section = []
                continue

        if captured:
            current_section.append(line)

    # Add last section if we were capturing
    if captured and current_section:
        sections.extend(current_section)

    if not sections:
        # Fallback: return first portion of document
        return f"📋 Previous Session Memory (truncated):\n{content[:1500]}..."

    return "📋 === CROSS-SESSION MEMORY ===\n" + "\n".join(sections) + "\n📋 === END OF MEMORY ==="


def _format_jsonl_memory(entries: list) -> str:
    """Format JSONL entries into a prompt section.

    Args:
        entries: List of JSONL entry dicts

    Returns:
        Formatted memory string
    """
    lines = ["📋 === CROSS-SESSION MEMORY (from JSONL) ==="]

    for entry in entries:
        etype = entry.get("type", "")
        name = entry.get("name", "")
        entity_type = entry.get("entityType", "")
        observations = entry.get("observations", [])

        if etype == "entity":
            lines.append(f"  📌 {name} ({entity_type})")
            for obs in observations[:2]:
                lines.append(f"     • {obs}")

    lines.append("📋 === END OF MEMORY ===")
    return "\n".join(lines)


# ─── Memory Saver (for use during session) ────────────────────────────────────

def save_conversation_summary(workspace_dir: str, summary: dict):
    """Save a conversation summary for future sessions.

    Deduplicates: if an entry with the same summary text already exists,
    it will NOT be added again. This prevents context overflow from
    repeated Robot sessions.

    Args:
        workspace_dir: The workspace directory
        summary: Dictionary with 'summary' and 'key_points' keys
    """
    ws = Path(workspace_dir)
    memory_dir = ws / "memory_data"
    memory_dir.mkdir(parents=True, exist_ok=True)

    json_path = memory_dir / "conversation_history.json"

    # Load existing data
    data = {}
    if json_path.exists():
        data = load_json_memory(str(json_path)) or {}

    summary_text = summary.get("summary", "")

    # Deduplicate: check if same summary already exists
    conversations = data.get("conversations", [])
    for existing in conversations:
        if existing.get("summary", "") == summary_text:
            # Update the existing entry's date and key_points instead of duplicating
            existing["date"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            existing["key_points"] = summary.get("key_points", [])
            data["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            try:
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            except IOError:
                pass
            return  # Skip duplicate, already updated

    # Add new conversation summary (not a duplicate)
    conversations.append({
        "session_id": f"session-{len(conversations) + 1}",
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "summary": summary_text,
        "key_points": summary.get("key_points", [])
    })

    # Enforce max conversations limit
    if len(conversations) > MAX_CONVERSATIONS * 2:
        # Keep most recent, but always keep non-Robot entries
        robot = [c for c in conversations if '[Robot]' in c.get('summary', '')]
        non_robot = [c for c in conversations if '[Robot]' not in c.get('summary', '')]
        # Trim robot entries
        if len(robot) > MAX_CONVERSATIONS:
            robot = robot[-MAX_CONVERSATIONS:]
        # Combine
        data["conversations"] = non_robot + robot

    data["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Save back
    try:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"  {Colors.GREEN}✅ Conversation summary saved to memory{Colors.RESET}")
    except IOError as e:
        print(f"  {Colors.YELLOW}⚠️  Failed to save memory: {e}{Colors.RESET}")


def update_user_info(workspace_dir: str, user_info: dict):
    """Update or add user information in memory.

    Args:
        workspace_dir: The workspace directory
        user_info: Dictionary with user information
    """
    ws = Path(workspace_dir)
    memory_dir = ws / "memory_data"
    memory_dir.mkdir(parents=True, exist_ok=True)

    json_path = memory_dir / "conversation_history.json"

    data = {}
    if json_path.exists():
        data = load_json_memory(str(json_path)) or {}

    data["user"] = user_info
    data["last_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    try:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"  {Colors.GREEN}✅ User info updated in memory{Colors.RESET}")
    except IOError as e:
        print(f"  {Colors.YELLOW}⚠️  Failed to update memory: {e}{Colors.RESET}")
