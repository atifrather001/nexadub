"""Name, version and links. The one place the version number is set."""

APP_NAME = "NexaDub"
APP_VERSION = "2.1.0"
PUBLISHER = "NexaSecure Cloud and AI"
TAGLINE = f"An App by {PUBLISHER}"
COPYRIGHT = f"© 2026 {PUBLISHER}"
REPO_URL = "https://github.com/atifrather001/nexadub"


def installer_name(version: str, platform: str) -> str | None:
    """The release file for this computer. The build scripts use the same names."""
    if platform == "darwin":
        return f"{APP_NAME}-{version}-macOS-arm64.dmg"
    if platform == "win32":
        return f"{APP_NAME}-{version}-Windows-x64-Setup.exe"
    return None


if __name__ == "__main__":
    print(APP_VERSION)
