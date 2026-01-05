"""Command-line interface for BigQuery Agent."""

import asyncio
import io
import sys
import time
from contextlib import redirect_stderr
from colorama import init, Fore, Style
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .agent import create_bigquery_agent, DEFAULT_PROJECT_ID, DEFAULT_DATASET

# Initialize colorama for Windows support
init()


class FilteredStderr:
    """Filter out specific warning messages from stderr."""
    
    SUPPRESSED_MESSAGES = [
        "non-text parts in the response",
        "function_call",
        "concatenated text result",
    ]
    
    def __init__(self, original_stderr):
        self.original_stderr = original_stderr
    
    def write(self, msg):
        # Check if message should be suppressed
        if any(suppressed in msg for suppressed in self.SUPPRESSED_MESSAGES):
            return  # Suppress this message
        self.original_stderr.write(msg)
    
    def flush(self):
        self.original_stderr.flush()

# Spinner characters for loading indicator
SPINNER_CHARS = ['|', '/', '-', '\\']


class Spinner:
    """Async spinner for showing progress during long operations."""
    
    def __init__(self):
        self.running = False
        self.task = None
    
    async def _spin(self):
        """Animate the spinner."""
        idx = 0
        while self.running:
            # Write spinner char, then backspace to overwrite it next time
            sys.stdout.write(f"{SPINNER_CHARS[idx]}")
            sys.stdout.flush()
            await asyncio.sleep(0.25)  # 250ms per frame
            sys.stdout.write("\b")  # Backspace
            sys.stdout.flush()
            idx = (idx + 1) % len(SPINNER_CHARS)
    
    def start(self):
        """Start the spinner."""
        self.running = True
        self.task = asyncio.create_task(self._spin())
    
    async def stop(self):
        """Stop the spinner."""
        self.running = False
        if self.task:
            await self.task
            # Clear the spinner character
            sys.stdout.write(" \b")
            sys.stdout.flush()


def mask_project_id(project_id: str) -> str:
    """Mask the project ID, showing only the last 3 characters."""
    if len(project_id) <= 3:
        return project_id
    return "*" * (len(project_id) - 3) + project_id[-3:]


def mask_sensitive_output(text: str) -> str:
    """Replace the project ID with masked version in any output text."""
    if DEFAULT_PROJECT_ID in text:
        return text.replace(DEFAULT_PROJECT_ID, mask_project_id(DEFAULT_PROJECT_ID))
    return text


async def run_cli():
    """Run the interactive CLI for the BigQuery agent."""
    # Install stderr filter to suppress SDK warnings
    sys.stderr = FilteredStderr(sys.stderr)
    
    print(f"{Fore.GREEN}{'=' * 60}")
    print("BigQuery SQL Agent")
    print(f"{'=' * 60}{Style.RESET_ALL}")
    print(f"Google Cloud Project ID: {Fore.CYAN}{mask_project_id(DEFAULT_PROJECT_ID)}{Style.RESET_ALL}")
    print(f"Default BigQuery Dataset: {Fore.CYAN}{DEFAULT_DATASET}{Style.RESET_ALL}")
    print(f"{Fore.GREEN}{'-' * 60}{Style.RESET_ALL}")
    print("Ask questions about your BigQuery data.")
    print(f"Type {Fore.RED}'quit'{Style.RESET_ALL} or {Fore.RED}'exit'{Style.RESET_ALL} to stop.\n")
    
    # Create the agent
    try:
        agent = create_bigquery_agent()
    except ValueError as e:
        print(f"Error: {e}")
        return
    
    # Create session service and runner
    session_service = InMemorySessionService()
    runner = Runner(
        agent=agent,
        app_name="bigquery_agent",
        session_service=session_service,
    )
    
    # Create a session
    session = await session_service.create_session(
        app_name="bigquery_agent",
        user_id="cli_user",
    )
    
    while True:
        try:
            # Get user input
            user_input = input(f"\n{Fore.CYAN}You: {Style.RESET_ALL}").strip()
            
            if not user_input:
                continue
            
            if user_input.lower() in ("quit", "exit"):
                print(f"{Fore.GREEN}Goodbye!{Style.RESET_ALL}")
                break
            
            # Create the message content
            content = types.Content(
                role="user",
                parts=[types.Part(text=user_input)],
            )
            
            # Run the agent and collect response
            print(f"\n{Fore.YELLOW}Agent: ", end="", flush=True)
            
            # Start spinner and timer
            spinner = Spinner()
            spinner.start()
            first_response = True
            start_time = time.time()
            
            # Token tracking
            input_tokens = 0
            output_tokens = 0
            
            async for event in runner.run_async(
                user_id="cli_user",
                session_id=session.id,
                new_message=content,
            ):
                # Try to extract token usage from event
                if hasattr(event, "usage_metadata"):
                    usage = event.usage_metadata
                    if hasattr(usage, "prompt_token_count"):
                        input_tokens = usage.prompt_token_count or 0
                    if hasattr(usage, "candidates_token_count"):
                        output_tokens = usage.candidates_token_count or 0
                
                # Print text responses as they stream
                if hasattr(event, "content") and event.content:
                    for part in event.content.parts:
                        if hasattr(part, "text") and part.text:
                            # Stop spinner on first text response
                            if first_response:
                                await spinner.stop()
                                first_response = False
                            # Mask project ID in output
                            masked_text = mask_sensitive_output(part.text)
                            print(masked_text, end="", flush=True)
            
            # Calculate duration
            duration = time.time() - start_time
            
            # Make sure spinner is stopped if no text was received
            if first_response:
                await spinner.stop()
            
            print(f"{Style.RESET_ALL}")  # Reset color after response
            
            # Print stats
            print(f"{Fore.MAGENTA}────────────────────────────────────────")
            print(f"Duration: {duration:.2f}s | Tokens: {input_tokens} in / {output_tokens} out")
            print(f"────────────────────────────────────────{Style.RESET_ALL}")
            
        except KeyboardInterrupt:
            print(f"\n\n{Fore.GREEN}Goodbye!{Style.RESET_ALL}")
            break
        except Exception as e:
            print(f"{Style.RESET_ALL}\n{Fore.RED}Error: {e}{Style.RESET_ALL}")


def main():
    """Entry point for the CLI."""
    asyncio.run(run_cli())


if __name__ == "__main__":
    main()
