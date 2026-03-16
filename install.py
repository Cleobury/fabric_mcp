import os
import subprocess
import sys
import json
from pathlib import Path

def install_package():
    print("Installing package in editable mode...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-e", "."])
        print("Installation successful!")
    except subprocess.CalledProcessError as e:
        print(f"Installation failed: {e}")
        sys.exit(1)

def generate_snippets():
    python_exe = sys.executable
    
    gemini_snippet = {
        "mcpServers": [
            {
                "id": "fabric-graphql",
                "command": python_exe,
                "args": ["-m", "fabric_mcp.server"],
                "env": {
                    "FABRIC_GRAPHQL_ENDPOINT": "REPLACE_WITH_YOUR_ENDPOINT_URL",
                    "FABRIC_TOKEN": "REPLACE_WITH_YOUR_TOKEN_OR_REMOVE_IF_USING_AZURE_AUTH"
                }
            }
        ]
    }

    copilot_snippet = {
        "mcpServers": {
            "fabric-graphql": {
                "command": python_exe,
                "args": ["-m", "fabric_mcp.server"],
                "env": {
                    "FABRIC_GRAPHQL_ENDPOINT": "REPLACE_WITH_YOUR_ENDPOINT_URL",
                    "FABRIC_TOKEN": "REPLACE_WITH_YOUR_TOKEN_OR_REMOVE_IF_USING_AZURE_AUTH"
                }
            }
        }
    }

    project_root = Path(__file__).parent.absolute()
    print("Generating configuration snippets...")
    
    with open(project_root / "GEMINI_CONFIG_SNIPPET.json", "w") as f:
        json.dump(gemini_snippet, f, indent=2)
    
    with open(project_root / "COPILOT_CONFIG_SNIPPET.json", "w") as f:
        json.dump(copilot_snippet, f, indent=2)

    print(f"Created GEMINI_CONFIG_SNIPPET.json and COPILOT_CONFIG_SNIPPET.json in {project_root}")
    print("\nNext Steps:")
    print("1. Set your FABRIC_GRAPHQL_ENDPOINT in the generated snippets.")
    print("2. Copy the snippet into your client configuration (Gemini or Copilot).")

if __name__ == "__main__":
    install_package()
    generate_snippets()
