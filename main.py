"""
main.py — Application Entry Point for ProofLab
===============================================
Run directly from VS Code or your terminal:
    python main.py
"""

from pathlib import Path

from engine import APP_NAME
from gui import ProofLabApp


def main() -> None:
    project_root = Path(__file__).resolve().parent
    config_path = project_root / "config.json"

    print(f"\n[{APP_NAME}] Launching local desktop interface...")
    print(f"[{APP_NAME}] Settings file: {config_path.name}")
    print(f"[{APP_NAME}] Keep this terminal open to watch live batch logs & skip notices.\n")

    app = ProofLabApp(config_path=config_path)
    app.mainloop()


if __name__ == "__main__":
    main()


