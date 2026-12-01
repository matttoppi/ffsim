import os

from ffsim.paths import PROJECT_ROOT


def env_value(name):
    """Read a key from the environment, else from the checkout's ignored .env file."""
    value = os.environ.get(name)
    if value:
        return value
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            key, _, found = line.partition("=")
            if key.strip() == name and found.strip():
                return found.strip().strip("\"'")
    raise RuntimeError(f"Set {name} in the environment or in .env")
