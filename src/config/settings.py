"""Configuration management with Pydantic v2 Settings."""

from typing import Optional
from pathlib import Path
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from urllib.parse import urlparse
import warnings


class Settings(BaseSettings):
    """Application settings loaded from environment variables and validated at startup."""
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",           # Ignore unknown env vars
        populate_by_name=True,    # Allow both field name and alias in __init__
    )
    
    # ===== API Configuration =====
    api_key: str = Field(
        ...,  # Required field
        alias="OPENAI_API_KEY",
        description="OpenRouter API key (from https://openrouter.ai/keys)"
    )
    
    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        placeholders = [
            "your_api_key_here",
            "your_openrouter_api_key_here",
            "sk-your-key-here",
            "ollama",
            "test",
            "none",
            ""
        ]
        
        if v.lower() in placeholders or len(v) < 10:
            raise ValueError(
                "Invalid API key detected.\n"
                "Please set OPENAI_API_KEY in .env file.\n"
                "Get your key from: https://openrouter.ai/keys"
            )
        
        return v
    
    api_base_url: str = Field(
        default="https://openrouter.ai/api/v1",
        alias="API_BASE_URL",
        description="LLM API base URL (OpenRouter/OpenAI compatible)"
    )
    
    @field_validator("api_base_url")
    @classmethod
    def validate_api_url(cls, v: str) -> str:
        """Validate API URL to prevent Ollama misconfigurations."""
        # Check for Ollama patterns
        ollama_patterns = [
            "localhost:11434",
            "127.0.0.1:11434",
            "0.0.0.0:11434"
        ]
        
        for pattern in ollama_patterns:
            if pattern in v.lower():
                raise ValueError(
                    f"Ollama localhost URL detected: {v}\n"
                    "This codebase uses OpenRouter, not Ollama.\n"
                    "Set API_BASE_URL=https://openrouter.ai/api/v1"
                )
        
        # Enforce HTTPS (except localhost for dev)
        if not v.startswith("https://") and "localhost" not in v and "127.0.0.1" not in v:
            raise ValueError(f"API_BASE_URL must use HTTPS. Got: {v}")
        
        # Validate URL format
        parsed = urlparse(v)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError(f"Invalid API_BASE_URL format: {v}")
        
        return v
    
    model_name: str = Field(
        default="upstage/solar-pro",
        alias="MODEL_NAME",
        description="Model to use (OpenRouter format: provider/model:version)"
    )
    
    @field_validator("model_name")
    @classmethod
    def validate_model_name(cls, v: str) -> str:
        """Validate model name format."""
        if not v or len(v) < 2:
            raise ValueError("MODEL_NAME cannot be empty")
        # Check for Ollama models
        ollama_patterns = ["llama3:", "mistral:", "codellama:", "phi3:"]
        for pattern in ollama_patterns:
            if v.lower().startswith(pattern):
                raise ValueError(
                    f"Ollama model name detected: {v}\n"
                    "Use OpenRouter format: provider/model:version\n"
                    "Example: upstage/solar-pro"
                )
        
        return v
    
    # ===== Network Configuration =====
    proxy_url: Optional[str] = Field(
        default=None,
        alias="PROXY_URL",
        description="HTTP proxy URL for network requests"
    )
    
    http_timeout: float = Field(
        default=120.0,
        alias="HTTP_TIMEOUT",
        description="HTTP request timeout in seconds"
    )
    
    @field_validator("http_timeout")
    @classmethod
    def validate_timeout(cls, v: float) -> float:
        """Validate timeout is reasonable."""
        if v > 300:
            warnings.warn(
                f"HTTP_TIMEOUT is very high: {v}s\n"
                "Recommended for cloud APIs: 60-120 seconds"
            )
        
        if v < 10:
            raise ValueError("HTTP_TIMEOUT too low (min 10s)")
        
        return v
    
    # ===== Browser Configuration =====
    user_data_dir: Path = Field(
        default=Path("./browser_data"),
        alias="USER_DATA_DIR",
        description="Directory for browser session persistence"
    )
    
    headless: bool = Field(
        default=False,
        alias="HEADLESS",
        description="Run browser in headless mode"
    )
    
    slow_mo: int = Field(
        default=50,
        ge=0,
        le=1000,
        alias="SLOW_MO",
        description="Milliseconds delay between actions (anti-fingerprint)"
    )

    chrome_channel: Optional[str] = Field(
        default="chrome",
        alias="CHROME_CHANNEL",
        description="Browser channel: 'chrome' (system Google Chrome), 'msedge', or empty string for Playwright bundled Chromium"
    )

    page_load_timeout: int = Field(
        default=60000,
        ge=5000,
        alias="PAGE_LOAD_TIMEOUT",
        description="Page load timeout in milliseconds"
    )
    
    action_timeout: int = Field(
        default=20000,
        ge=1000,
        alias="ACTION_TIMEOUT",
        description="Individual action timeout in milliseconds"
    )
    
    # ===== Agent Configuration =====
    max_steps: int = Field(
        default=50,
        ge=1,
        le=200,
        alias="MAX_STEPS",
        description="Maximum reasoning-action steps before giving up"
    )
    
    max_retry_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        alias="MAX_RETRY_ATTEMPTS",
        description="Retry attempts for failed LLM calls"
    )

    retry_wait_min: float = Field(
        default=2.0,
        ge=0.0,
        alias="RETRY_WAIT_MIN",
        description="Minimum seconds for exponential backoff between LLM retries"
    )

    retry_wait_max: float = Field(
        default=10.0,
        ge=1.0,
        alias="RETRY_WAIT_MAX",
        description="Maximum seconds for exponential backoff between LLM retries"
    )

    executor_retry_budget: int = Field(
        default=5,
        ge=1,
        le=20,
        alias="EXECUTOR_RETRY_BUDGET",
        description="Max actions allowed during a verifier-triggered step retry"
    )

    executor_history_window: int = Field(
        default=10,
        ge=2,
        le=50,
        alias="EXECUTOR_HISTORY_WINDOW",
        description="Number of recent messages kept in executor conversation history"
    )

    captcha_wait_seconds: float = Field(
        default=3.0,
        ge=1.0,
        le=30.0,
        alias="CAPTCHA_WAIT_SECONDS",
        description="Seconds to wait between CAPTCHA presence checks"
    )

    agent_step_delay: float = Field(
        default=1.0,
        ge=0.0,
        le=10.0,
        alias="AGENT_STEP_DELAY",
        description="Seconds to wait between agent steps to avoid overload"
    )

    # ===== Rate Limiting & Action Limits =====
    rate_limit_seconds: float = Field(
        default=15.0,
        ge=0.0,
        alias="RATE_LIMIT_SECONDS",
        description="Minimum seconds between consecutive LLM API calls"
    )

    dom_element_limit: int = Field(
        default=50,
        ge=10,
        le=500,
        alias="DOM_ELEMENT_LIMIT",
        description="Maximum interactive elements shown to LLM per observation"
    )

    max_wait_seconds: float = Field(
        default=30.0,
        ge=1.0,
        le=300.0,
        alias="MAX_WAIT_SECONDS",
        description="Maximum seconds the wait() tool may pause execution"
    )

    use_function_calling: bool = Field(
        default=True,
        alias="USE_FUNCTION_CALLING",
        description="Use OpenAI function calling (tools) for structured LLM output"
    )

    # ===== Security =====
    security_confirmation_enabled: bool = Field(
        default=True,
        alias="SECURITY_CONFIRMATION_ENABLED",
        description="Require terminal confirmation before critical actions (payment, deletion, submission)"
    )

    security_dry_run: bool = Field(
        default=False,
        alias="SECURITY_DRY_RUN",
        description="Dry-run mode: log critical actions but skip execution (implies confirmation disabled)"
    )

    # ===== LLM Configuration =====
    max_tokens: int = Field(
        default=2000,
        ge=100,
        alias="MAX_TOKENS",
        description="Maximum tokens in LLM response"
    )

    verify_max_tokens: int = Field(
        default=500,
        ge=100,
        alias="VERIFY_MAX_TOKENS",
        description="Maximum tokens in verifier LLM response (short structured output)"
    )

    planner_temperature: float = Field(
        default=0.2,
        ge=0.0,
        le=2.0,
        alias="PLANNER_TEMPERATURE",
        description="LLM temperature for the planner (slightly creative for step decomposition)"
    )

    temperature: float = Field(
        default=0.1,
        ge=0.0,
        le=2.0,
        alias="TEMPERATURE",
        description="LLM temperature (lower = more deterministic)"
    )
    
    # ===== DOM Processing =====
    text_block_max_length: int = Field(
        default=200,
        ge=50,
        alias="TEXT_BLOCK_MAX_LENGTH",
        description="Maximum characters per text block in DOM"
    )
    
    dom_max_tokens_estimate: int = Field(
        default=10000,
        ge=1000,
        alias="DOM_MAX_TOKENS_ESTIMATE",
        description="Maximum estimated tokens for DOM representation"
    )
    
    # ===== Loop Detection =====
    loop_detection_window: int = Field(
        default=3,
        ge=2,
        le=10,
        alias="LOOP_DETECTION_WINDOW",
        description="Number of states to check for loops"
    )
    
    max_identical_states: int = Field(
        default=5,
        ge=2,
        alias="MAX_IDENTICAL_STATES",
        description="Maximum identical states before intervention"
    )
    
    # ===== Stealth Configuration =====
    enable_stealth: bool = Field(
        default=True,
        alias="ENABLE_STEALTH",
        description="Enable playwright-stealth mode"
    )
    
    typing_speed_min: int = Field(
        default=50,
        ge=10,
        alias="TYPING_SPEED_MIN",
        description="Minimum ms delay between keystrokes"
    )
    
    typing_speed_max: int = Field(
        default=150,
        ge=50,
        alias="TYPING_SPEED_MAX",
        description="Maximum ms delay between keystrokes"
    )
    
    # ===== Debugging =====
    debug_mode: bool = Field(
        default=False,
        alias="DEBUG_MODE",
        description="Enable debug logging and screenshots on error"
    )
    
    screenshot_dir: Path = Field(
        default=Path("./screenshots"),
        alias="SCREENSHOT_DIR",
        description="Directory for error screenshots"
    )
    
    @model_validator(mode='after')
    def create_directories(self) -> 'Settings':
        """Create required directories if they don't exist."""
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        return self


def load_settings() -> Settings:
    """Load and validate settings from environment."""
    return Settings()