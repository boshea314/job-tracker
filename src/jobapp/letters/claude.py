"""Reaching Claude: an installed Claude Code (the user's Claude plan) or their own API key.

Claude Code comes first by default; Settings > Letters can put the API key first instead.

Every call asks for JSON matching a schema, so replies always parse. The API key is read
from the keychain only for the call and is never logged, shown or put in an error.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy.orm import Session

from jobapp import keychain
from jobapp.models import Setting

DEFAULT_MODEL = "claude-opus-5-5"
MODEL_CHOICES = [  # (label, model id) shown in Settings
    ("Claude Opus 5.5 (best letters)", "claude-opus-5-5"),
    ("Claude Sonnet 5.5 (faster, lower cost)", "claude-sonnet-5-5"),
]
MODEL_SETTING = "claude_model"
ROUTE_SETTING = "claude_route"
ROUTE_CHOICES = [  # (label, value) shown in Settings
    ("Claude Code (uses your Claude plan)", "claude_code"),
    ("My own API key (billed by Anthropic separately)", "api_key"),
]
DEFAULT_ROUTE = "claude_code"
EFFORT = "high"
CLI_TIMEOUT = 600  # seconds


class ClaudeUnavailable(Exception):
    """No way to reach Claude, or a call failed. The message is safe to show the user."""


class Backend(Protocol):
    name: str

    def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]: ...


def get_route(session: Session) -> str:
    row = session.get(Setting, ROUTE_SETTING)
    return row.value if row and row.value in {r for _, r in ROUTE_CHOICES} else DEFAULT_ROUTE


def set_route(session: Session, route: str) -> None:
    if route not in {r for _, r in ROUTE_CHOICES}:
        raise ValueError(f"Unknown route {route!r}")
    row = session.get(Setting, ROUTE_SETTING) or Setting(key=ROUTE_SETTING)
    row.value = route
    session.add(row)


def get_model(session: Session) -> str:
    row = session.get(Setting, MODEL_SETTING)
    return row.value if row and row.value else DEFAULT_MODEL


def set_model(session: Session, model: str) -> None:
    if model not in {m for _, m in MODEL_CHOICES}:
        raise ValueError(f"Unknown model {model!r}")
    row = session.get(Setting, MODEL_SETTING) or Setting(key=MODEL_SETTING)
    row.value = model
    session.add(row)


@dataclass
class ApiBackend:
    """The user's own Anthropic API key."""
    api_key: str
    model: str = DEFAULT_MODEL
    name: str = "your Claude API key"

    def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        import anthropic

        # Explicit key: never pick up other credentials from the environment.
        client = anthropic.Anthropic(api_key=self.api_key)
        try:
            with client.beta.messages.stream(
                model=self.model,
                max_tokens=32000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": EFFORT,
                               "format": {"type": "json_schema", "schema": schema}},
                # If a safety check declines, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                response = stream.get_final_message()
        except anthropic.AuthenticationError:
            raise ClaudeUnavailable("Your Claude API key was refused. Check it in Settings "
                                    "> Claude API key.") from None
        except anthropic.PermissionDeniedError:
            raise ClaudeUnavailable("Your API key isn't allowed to use this model.") from None
        except anthropic.RateLimitError:
            raise ClaudeUnavailable("Claude is busy or your account hit its rate limit. "
                                    "Try again in a minute.") from None
        except anthropic.BadRequestError as e:
            low = str(getattr(e, "message", "")).lower()
            if "credit" in low:
                raise ClaudeUnavailable("Your Anthropic account is out of credits. Add some "
                                        "under Billing in the Claude Console.") from None
            raise ClaudeUnavailable("Claude couldn't take this request.") from None
        except anthropic.APIConnectionError:
            raise ClaudeUnavailable("Couldn't reach Claude. Check your internet connection.") \
                from None
        except anthropic.APIStatusError:
            raise ClaudeUnavailable("Claude had a problem. Try again shortly.") from None
        if response.stop_reason == "refusal":
            raise ClaudeUnavailable("Claude declined to write this one.")
        if response.stop_reason == "max_tokens":
            raise ClaudeUnavailable("Claude's reply was cut off. Try again.")
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise ClaudeUnavailable("Claude's reply wasn't in the expected format.") from None


@dataclass
class ClaudeCodeBackend:
    """An installed, signed-in Claude Code, run with every tool turned off."""
    executable: str
    model: str = DEFAULT_MODEL
    name: str = "Claude Code"

    def command(self, system: str, schema: dict[str, Any]) -> list[str]:
        return [self.executable, "-p", "--output-format", "json",
                "--json-schema", json.dumps(schema),
                "--system-prompt", system,
                "--model", self.model,
                "--tools", "",              # no file, shell or web tools
                "--strict-mcp-config",      # and no MCP servers
                "--no-session-persistence",
                "--max-turns", "4"]

    def ask(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        # An empty working folder, so no project instructions are picked up.
        with tempfile.TemporaryDirectory() as empty:
            try:
                done = subprocess.run(self.command(system, schema), input=prompt,
                                      capture_output=True, text=True, encoding="utf-8",
                                      cwd=empty, timeout=CLI_TIMEOUT)
            except subprocess.TimeoutExpired:
                raise ClaudeUnavailable("Claude Code took too long. Try again.") from None
            except OSError:
                raise ClaudeUnavailable("Couldn't start Claude Code.") from None
        try:
            result = json.loads(done.stdout)
        except json.JSONDecodeError:
            raise ClaudeUnavailable("Claude Code didn't answer. Make sure it's signed in "
                                    "(run `claude` once in a terminal).") from None
        if result.get("is_error") or not result.get("structured_output"):
            raise ClaudeUnavailable("Claude Code couldn't produce the letter. Try again.")
        return result["structured_output"]


def find_claude_code() -> str | None:
    """Claude Code on the PATH, or in its installer's usual folder.

    An app opened from the desktop menu may not have ~/.local/bin on its PATH.
    """
    if found := shutil.which("claude"):
        return found
    name = "claude.exe" if sys.platform.startswith("win") else "claude"
    for folder in (Path.home() / ".local" / "bin", Path.home() / ".claude" / "local"):
        if (folder / name).is_file():
            return str(folder / name)
    return None


def choose_backend(session: Session) -> Backend:
    """The preferred way to reach Claude, or the other one if it isn't set up."""
    model = get_model(session)
    try:
        key = keychain.get_api_key()
    except keychain.KeychainUnavailable:
        key = None
    exe = find_claude_code()
    code = ClaudeCodeBackend(exe, model) if exe else None
    api = ApiBackend(key, model) if key else None
    order = [code, api] if get_route(session) == "claude_code" else [api, code]
    for backend in order:
        if backend is not None:
            return backend
    raise ClaudeUnavailable(
        "Cover letters need Claude. Install and sign in to Claude Code (it uses your Claude "
        "plan), or add your own API key in Settings > Claude API key.")
