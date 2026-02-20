#!/usr/bin/env python3
"""CogniWeb Browser Agent — main entry point.

Autonomous web agent: Plan → Execute → Verify.
Starts an interactive session, asks for a task, and runs it end-to-end.
"""

import asyncio
import signal
import sys
import logging
from pathlib import Path

# Force UTF-8 output on Windows to handle unicode characters (arrows, emoji, etc.)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import load_settings
from src.core.exceptions import ConfigurationError, AgentCriticalError
from src.infrastructure import BrowserService, LLMService
from src.agent import AgentOrchestrator

# Configure basic logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('agent.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


class GracefulShutdown:
    """
    Handle shutdown signals gracefully.
    
    Why needed?
    - SIGINT (Ctrl+C) and SIGTERM must trigger clean browser shutdown
    - Prevents zombie browser processes
    - Ensures resources are released properly
    """
    
    def __init__(self):
        self.shutdown_requested = False
    
    def request_shutdown(self, signum, frame):
        """Signal handler."""
        logger.warning("Shutdown requested — cleaning up")
        print("\n[SHUTDOWN] Interrupt received, cleaning up...")
        self.shutdown_requested = True


async def main() -> int:
    """
    Main async entry point.
    
    Returns:
        Exit code (0 = success, 1 = failure)
    """
    print("\n" + "="*70)
    print("   CogniWeb Browser Agent")
    print("   Plan  →  Execute  →  Verify")
    print("="*70 + "\n")
    
    # Setup signal handling
    shutdown = GracefulShutdown()
    signal.signal(signal.SIGINT, shutdown.request_shutdown)
    signal.signal(signal.SIGTERM, shutdown.request_shutdown)
    
    try:
        # Load and validate configuration
        settings = load_settings()
        logger.info("Configuration loaded — model: %s, max_steps: %d", settings.model_name, settings.max_steps)
        print("Configuration loaded")
        print(f"  Model    : {settings.model_name}")
        print(f"  Max steps: {settings.max_steps}")
        print(f"  Stealth  : {'on' if settings.enable_stealth else 'off'}")
        print(f"  Security : {'on' if settings.security_confirmation_enabled else 'off'}")
        print(f"  Fn calls : {'on' if settings.use_function_calling else 'off (JSON fallback)'}")
        
    except ConfigurationError as e:
        logger.error(f"Configuration Error: {e}")
        print(f"❌ Configuration Error: {e}")
        return 1
    
    # Get task from user
    print("\n" + "-"*70)
    task = input("Task: ").strip()
    if not task:
        print("No task provided.")
        return 1

    starting_url = input("Starting URL (optional, press Enter to skip): ").strip() or None
    print("-"*70 + "\n")
    
    # Create services with dependency injection
    browser = BrowserService(settings)
    llm = LLMService(settings)
    
    try:
        # Use context managers for guaranteed cleanup
        async with browser, llm:
            logger.info("Browser and LLM services initialized")
            print("Browser launched\n")
            
            # Create orchestrator
            orchestrator = AgentOrchestrator(settings, browser, llm)
            
            # Run task
            result = await orchestrator.run(task, starting_url)
            
            # Display result
            print("\n" + "="*70)
            if result.success:
                logger.info("Task completed in %d actions (%.1fs)", result.steps_taken, result.total_duration_seconds)
                print("TASK COMPLETED")
            else:
                logger.warning("Task ended without full completion: %s", result.summary)
                print("TASK INCOMPLETE")
            print("="*70)
            print(f"  Summary  : {result.summary}")
            print(f"  Actions  : {result.steps_taken}")
            print(f"  Duration : {result.total_duration_seconds:.1f}s")
            if result.final_url:
                print(f"  Final URL: {result.final_url}")
            if result.context_data:
                print(f"  Stored   : {list(result.context_data.keys())}")
            
            return 0 if result.success else 1
    
    except AgentCriticalError as e:
        logger.critical("Critical error: %s", e, exc_info=True)
        print(f"\n[CRITICAL] {e}")
        if e.context.get("screenshot_path"):
            print(f"  Screenshot: {e.context['screenshot_path']}")
        if e.context.get("html_dump_path"):
            print(f"  HTML dump : {e.context['html_dump_path']}")
        return 1

    except Exception as e:
        logger.exception("Unexpected error")
        print(f"\n[ERROR] {e}")
        import traceback
        traceback.print_exc()
        return 1

    finally:
        print("\nCleanup complete.")


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
