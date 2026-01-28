"""Comprehensive tracking system for subagent tool calls using hooks and message stream."""

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any
from collections import defaultdict

logger = logging.getLogger(__name__)


@dataclass
class ToolCallRecord:
    """Record of a single tool call."""
    timestamp: str
    tool_name: str
    tool_input: Dict[str, Any]
    tool_use_id: str
    subagent_type: str
    parent_tool_use_id: Optional[str] = None
    tool_output: Optional[Any] = None
    error: Optional[str] = None


@dataclass
class SubagentSession:
    """Information about a subagent execution session."""
    subagent_type: str
    parent_tool_use_id: str
    spawned_at: str
    description: str
    prompt_preview: str
    subagent_id: str  # Unique identifier like "RESEARCHER-1"
    tool_calls: List[ToolCallRecord] = field(default_factory=list)


class SubagentTracker:
    """
    Tracks all tool calls made by subagents using both hooks and message stream parsing.

    This tracker:
    1. Monitors the message stream to detect subagent spawns via Task tool
    2. Uses hooks (PreToolUse/PostToolUse) to capture all tool invocations
    3. Associates tool calls with their originating subagent
    4. Logs tool usage to console and transcript files
    """

    def __init__(self, transcript_writer=None, session_dir: Optional[Path] = None):
        # Map: parent_tool_use_id -> SubagentSession
        self.sessions: Dict[str, SubagentSession] = {}

        # Map: tool_use_id -> ToolCallRecord (for efficient lookup in post hook)
        self.tool_call_records: Dict[str, ToolCallRecord] = {}

        # Current execution context (from message stream)
        self._current_parent_id: Optional[str] = None

        # Counter for each subagent type to create unique IDs
        self.subagent_counters: Dict[str, int] = defaultdict(int)

        # Transcript writer for logging clean output
        self.transcript_writer = transcript_writer

        # Tool call detail log (JSONL format)
        self.tool_log_file = None
        if session_dir:
            tool_log_path = session_dir / "tool_calls.jsonl"
            self.tool_log_file = open(tool_log_path, "w", encoding="utf-8")

        logger.debug("SubagentTracker initialized")

    def register_subagent_spawn(
        self,
        tool_use_id: str,
        subagent_type: str,
        description: str,
        prompt: str
    ) -> str:
        """
        Register a new subagent spawn detected from the message stream.

        Args:
            tool_use_id: The ID of the Task tool use block
            subagent_type: Type of subagent (e.g., 'researcher', 'report-writer')
            description: Brief description of the task
            prompt: The full prompt given to the subagent

        Returns:
            The generated subagent_id (e.g., 'RESEARCHER-1')
        """
        # Increment counter for this subagent type and create unique ID
        self.subagent_counters[subagent_type] += 1
        subagent_id = f"{subagent_type.upper()}-{self.subagent_counters[subagent_type]}"

        session = SubagentSession(
            subagent_type=subagent_type,
            parent_tool_use_id=tool_use_id,
            spawned_at=datetime.now().isoformat(),
            description=description,
            prompt_preview=prompt[:200] + "..." if len(prompt) > 200 else prompt,
            subagent_id=subagent_id
        )

        self.sessions[tool_use_id] = session
        logger.info(f"{'='*60}")
        logger.info(f"🚀 SUBAGENT SPAWNED: {subagent_id}")
        logger.info(f"{'='*60}")
        logger.info(f"Task: {description}")
        logger.info(f"{'='*60}")

        return subagent_id

    def set_current_context(self, parent_tool_use_id: Optional[str]):
        """
        Update the current execution context from message stream.

        Args:
            parent_tool_use_id: The parent tool use ID from the current message
        """
        self._current_parent_id = parent_tool_use_id

    def _log_tool_use(self, agent_label: str, tool_name: str, tool_input: Dict[str, Any] = None):
        """
        Helper method to log tool use to console, transcript, and detailed log.

        Args:
            agent_label: Label for the agent (e.g., "RESEARCHER-1", "MAIN AGENT")
            tool_name: Name of the tool being used
            tool_input: Optional tool input parameters for detailed logging
        """
        # For Skill tool, append the skill name and args to the console output
        if tool_name == "Skill" and tool_input and 'skill' in tool_input:
            skill_name = tool_input['skill']
            args = tool_input.get('args', '')

            # Show args if present (truncate if too long)
            if args:
                args_preview = args[:70] + "..." if len(args) > 70 else args
                message = f"\n[{agent_label}] → {tool_name} ({skill_name}): \"{args_preview}\""
            else:
                message = f"\n[{agent_label}] → {tool_name} ({skill_name})"
        # For Bash tool, show brief command preview or description
        elif tool_name == "Bash" and tool_input and 'command' in tool_input:
            command = tool_input['command']
            description = tool_input.get('description', '')
            # Use description if available, otherwise show first 50 chars of command
            if description:
                preview = description[:50] + "..." if len(description) > 50 else description
            else:
                preview = command[:50] + "..." if len(command) > 50 else command
            message = f"\n[{agent_label}] → {tool_name}: {preview}"
        # For WebSearch tool, show query preview
        elif tool_name == "WebSearch" and tool_input and 'query' in tool_input:
            query = tool_input['query']
            # Truncate long queries
            preview = query[:60] + "..." if len(query) > 60 else query
            message = f"\n[{agent_label}] → {tool_name}: \"{preview}\""
        else:
            message = f"\n[{agent_label}] → {tool_name}"

        logger.info(message.strip())
        if self.transcript_writer:
            self.transcript_writer.write(message)
        else:
            print(message, flush=True)

        # Transcript file only: add input details
        if self.transcript_writer and tool_input:
            detail = self._format_tool_input(tool_input)
            if detail:
                self.transcript_writer.write_to_file(f"    Input: {detail}\n")

    def _format_tool_input(self, tool_input: Dict[str, Any], max_length: int = 150) -> str:
        """Format tool input for human-readable logging."""
        if not tool_input:
            return ""

        # Skill: show skill name and args
        if 'skill' in tool_input:
            skill_name = tool_input.get('skill', '')
            args = tool_input.get('args', '')
            if args:
                return f"skill='{skill_name}' args='{args if len(args) <= max_length else args[:max_length] + '...'}'"
            return f"skill='{skill_name}'"

        # Bash: show command
        if 'command' in tool_input:
            command = str(tool_input['command'])
            description = tool_input.get('description', '')
            # Show description if available, otherwise show command
            if description:
                cmd_preview = command if len(command) <= max_length else command[:max_length] + '...'
                return f"cmd='{cmd_preview}' | {description}"
            else:
                return f"cmd='{command if len(command) <= max_length else command[:max_length] + '...'}'"

        # WebSearch: show query with domain filters
        if 'query' in tool_input:
            query = str(tool_input['query'])
            parts = [f"query='{query if len(query) <= max_length else query[:max_length] + '...'}'"]

            # Add allowed domains if present
            if 'allowed_domains' in tool_input and tool_input['allowed_domains']:
                domains = ', '.join(tool_input['allowed_domains'][:3])  # Show first 3
                if len(tool_input['allowed_domains']) > 3:
                    domains += f" (+{len(tool_input['allowed_domains']) - 3} more)"
                parts.append(f"allowed=[{domains}]")

            # Add blocked domains if present
            if 'blocked_domains' in tool_input and tool_input['blocked_domains']:
                domains = ', '.join(tool_input['blocked_domains'][:3])
                if len(tool_input['blocked_domains']) > 3:
                    domains += f" (+{len(tool_input['blocked_domains']) - 3} more)"
                parts.append(f"blocked=[{domains}]")

            return ' '.join(parts)

        # Write: show file path and content size
        if 'file_path' in tool_input and 'content' in tool_input:
            filename = Path(tool_input['file_path']).name
            return f"file='{filename}' ({len(tool_input['content'])} chars)"

        # Read/Glob: show path or pattern
        if 'file_path' in tool_input:
            return f"path='{tool_input['file_path']}'"
        if 'pattern' in tool_input:
            return f"pattern='{tool_input['pattern']}'"

        # Task: show subagent spawn
        if 'subagent_type' in tool_input:
            return f"spawn={tool_input.get('subagent_type', '')} ({tool_input.get('description', '')})"

        # Fallback: generic (truncated)
        return str(tool_input)[:max_length]

    def _log_tool_completion(self, agent_label: str, tool_name: str, duration: float, output_size: int, error: Optional[str] = None):
        """
        Log tool completion to console with timing info.

        Args:
            agent_label: Label for the agent (e.g., "RESEARCHER-1")
            tool_name: Name of the tool that completed
            duration: Duration in seconds
            output_size: Size of output in bytes
            error: Error message if failed
        """
        if error:
            status = f"✗ {tool_name} failed"
            message = f"\n[{agent_label}] {status}: {error[:50]}"
        else:
            status = f"✓ {tool_name} complete"
            # Format output size
            if output_size < 1024:
                size_str = f"{output_size}B"
            elif output_size < 1024 * 1024:
                size_str = f"{output_size/1024:.1f}KB"
            else:
                size_str = f"{output_size/(1024*1024):.1f}MB"

            message = f"\n[{agent_label}] {status} ({duration:.1f}s, {size_str})"

        logger.info(message.strip())
        if self.transcript_writer:
            self.transcript_writer.write(message)
        else:
            print(message, flush=True)

    def _log_to_jsonl(self, log_entry: Dict[str, Any]):
        """Write structured log entry to JSONL file."""
        if self.tool_log_file:
            self.tool_log_file.write(json.dumps(log_entry) + "\n")
            self.tool_log_file.flush()

    async def pre_tool_use_hook(self, hook_input, tool_use_id, context):
        """Hook callback for PreToolUse events - captures tool calls."""
        tool_name = hook_input['tool_name']
        tool_input = hook_input['tool_input']
        timestamp = datetime.now().isoformat()

        # Determine agent context
        is_subagent = self._current_parent_id and self._current_parent_id in self.sessions

        if is_subagent:
            session = self.sessions[self._current_parent_id]
            agent_id = session.subagent_id
            agent_type = session.subagent_type

            # Create and store record for subagent
            record = ToolCallRecord(
                timestamp=timestamp,
                tool_name=tool_name,
                tool_input=tool_input,
                tool_use_id=tool_use_id,
                subagent_type=agent_type,
                parent_tool_use_id=self._current_parent_id
            )
            session.tool_calls.append(record)
            self.tool_call_records[tool_use_id] = record

            # Log
            self._log_tool_use(agent_id, tool_name, tool_input)
            self._log_to_jsonl({
                "event": "tool_call_start",
                "timestamp": timestamp,
                "tool_use_id": tool_use_id,
                "agent_id": agent_id,
                "agent_type": agent_type,
                "tool_name": tool_name,
                "tool_input": tool_input,
                "parent_tool_use_id": self._current_parent_id
            })
        elif tool_name != 'Task':  # Skip Task calls for main agent (handled by spawn message)
            # Main agent tool call
            self._log_tool_use("MAIN AGENT", tool_name, tool_input)
            self._log_to_jsonl({
                "event": "tool_call_start",
                "timestamp": timestamp,
                "tool_use_id": tool_use_id,
                "agent_id": "MAIN_AGENT",
                "agent_type": "lead",
                "tool_name": tool_name,
                "tool_input": tool_input
            })

        return {'continue_': True}

    async def post_tool_use_hook(self, hook_input, tool_use_id, context):
        """Hook callback for PostToolUse events - captures tool results."""
        tool_response = hook_input.get('tool_response')
        record = self.tool_call_records.get(tool_use_id)

        if not record:
            return {'continue_': True}

        # Calculate duration
        start_time = datetime.fromisoformat(record.timestamp)
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        # Update record with output
        record.tool_output = tool_response

        # Check for errors
        error = tool_response.get('error') if isinstance(tool_response, dict) else None
        if error:
            record.error = error

        # Get agent info for logging
        session = self.sessions.get(record.parent_tool_use_id)
        agent_id = session.subagent_id if session else "MAIN_AGENT"
        agent_type = session.subagent_type if session else "lead"

        # Calculate output size
        output_size = len(str(tool_response)) if tool_response else 0

        # Log completion to console (visual feedback for user)
        self._log_tool_completion(agent_id, record.tool_name, duration, output_size, error)

        # Log completion to JSONL
        self._log_to_jsonl({
            "event": "tool_call_complete",
            "timestamp": end_time.isoformat(),
            "tool_use_id": tool_use_id,
            "agent_id": agent_id,
            "agent_type": agent_type,
            "tool_name": record.tool_name,
            "success": error is None,
            "error": error,
            "output_size": output_size,
            "duration_seconds": duration
        })

        return {'continue_': True}

    def close(self):
        """Close the tool log file."""
        if self.tool_log_file:
            self.tool_log_file.close()
