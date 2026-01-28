"""Entry point for crypto research agent using AgentDefinition for subagents."""

import argparse
import asyncio
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions, AgentDefinition, HookMatcher

from research_agent.utils.subagent_tracker import SubagentTracker
from research_agent.utils.transcript import setup_session, TranscriptWriter
from research_agent.utils.message_handler import process_assistant_message

# Load environment variables
load_dotenv()

# Paths to prompt files
PROMPTS_DIR = Path(__file__).parent / "prompts"


def load_prompt(filename: str) -> str:
    """Load a prompt from the prompts directory."""
    prompt_path = PROMPTS_DIR / filename
    with open(prompt_path, "r", encoding="utf-8") as f:
        return f.read().strip()


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Crypto Research Agent - Multi-agent crypto research system"
    )
    parser.add_argument(
        '--mode',
        choices=['fast', 'deep'],
        default='deep',
        help='Research mode: fast (2-3 min, 1-2 researchers, lighter searches) or deep (8-12 min, 3-4 researchers, comprehensive) [default: deep]'
    )
    return parser.parse_args()


async def chat(mode: str = 'deep'):
    """Start interactive chat with the crypto research agent."""

    # Check API key first, before creating any files
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("\nError: ANTHROPIC_API_KEY not found.")
        print("Set it in a .env file or export it in your shell.")
        print("Get your key at: https://console.anthropic.com/settings/keys\n")
        return

    # Setup session directory and transcript
    transcript_file, session_dir = setup_session()

    # Create transcript writer
    transcript = TranscriptWriter(transcript_file)

    # Load prompts and inject mode
    mode_upper = mode.upper()
    lead_agent_prompt = load_prompt("lead_agent.txt").replace("{MODE}", mode_upper)
    researcher_prompt = load_prompt("researcher.txt").replace("{MODE}", mode_upper)
    report_writer_prompt = load_prompt("report_writer.txt")

    # Initialize subagent tracker with transcript writer and session directory
    tracker = SubagentTracker(transcript_writer=transcript, session_dir=session_dir)

    # Define specialized crypto research subagents
    agents = {
        "researcher": AgentDefinition(
            description=(
                "Use this agent to research crypto projects, tokens, DeFi protocols, and market trends. "
                "The researcher uses web search to find project info, metrics, news, and analysis. "
                "Also uses Twitter/X search for sentiment, influencer opinions, and community discussions. "
                "Writes findings to files/research_notes/ for the report-writer."
            ),
            tools=["WebSearch", "Write", "Bash", "Skill"],
            prompt=researcher_prompt,
            model="haiku"
        ),
        "report-writer": AgentDefinition(
            description=(
                "Use to create professional crypto research reports. Reads research from files/research_notes/ "
                "and creates comprehensive Markdown research reports in files/reports/. "
                "Includes key metrics, tokenomics, competitive analysis, risk factors, and "
                "HOW TO PARTICIPATE section with airdrop/points earning instructions."
            ),
            tools=["Write", "Glob", "Read"],
            prompt=report_writer_prompt,
            model="haiku"
        )
    }

    # Set up hooks for tracking
    hooks = {
        'PreToolUse': [
            HookMatcher(
                matcher=None,  # Match all tools
                hooks=[tracker.pre_tool_use_hook]
            )
        ],
        'PostToolUse': [
            HookMatcher(
                matcher=None,  # Match all tools
                hooks=[tracker.post_tool_use_hook]
            )
        ]
    }

    options = ClaudeAgentOptions(
        permission_mode="bypassPermissions",
        setting_sources=["project"],  # Load skills from project .claude directory
        system_prompt=lead_agent_prompt,
        allowed_tools=["Task"],
        agents=agents,
        hooks=hooks,
        model="haiku"
    )

    mode_display = "FAST (2-3 min)" if mode == "fast" else "DEEP (8-12 min)"

    print("\n" + "=" * 50)
    print("  Crypto Research Agent")
    print("=" * 50)
    print(f"\nMode: {mode_display}")
    print("\nResearch any token, project, protocol, or trend.")
    print("Get comprehensive Markdown reports with airdrop guides.")
    print("\nExamples:")
    print("  - 'Research Arbitrum'")
    print("  - 'Research the AI crypto narrative'")
    print("  - 'Research Aave vs Compound'")
    print("\nType 'exit' to quit.\n")

    try:
        async with ClaudeSDKClient(options=options) as client:
            while True:
                # Get input
                try:
                    user_input = input("\nYou: ").strip()
                except (EOFError, KeyboardInterrupt):
                    break

                if not user_input or user_input.lower() in ["exit", "quit", "q"]:
                    break

                # Write user input to transcript (file only, not console)
                transcript.write_to_file(f"\nYou: {user_input}\n")

                # Send to agent
                await client.query(prompt=user_input)

                transcript.write("\nAgent: ", end="")

                # Stream and process response
                async for msg in client.receive_response():
                    if type(msg).__name__ == 'AssistantMessage':
                        process_assistant_message(msg, tracker, transcript)

                transcript.write("\n")
    finally:
        transcript.write("\n\nGoodbye!\n")
        transcript.close()
        tracker.close()
        print(f"\nSession logs saved to: {session_dir}")
        print(f"  - Transcript: {transcript_file}")
        print(f"  - Tool calls: {session_dir / 'tool_calls.jsonl'}")


if __name__ == "__main__":
    args = parse_args()
    asyncio.run(chat(mode=args.mode))
