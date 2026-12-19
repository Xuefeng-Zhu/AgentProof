"""Generate an explicit deployment manifest from the repository root."""

import base64
import json
from pathlib import Path

FILES = [
    "api/index.py",
    "agentproof/__init__.py",
    "agentproof/catalog.py",
    "agentproof/compare.py",
    "agentproof/discovery.py",
    "agentproof/legacy.py",
    "agentproof/plans.py",
    "agentproof/reputation.py",
    "agentproof/score.py",
    "proof/__init__.py",
    "proof/evidence.py",
    "proof/outcome.py",
    "proof/templates/match.html",
    "proof/templates/series.html",
    "proof/templates/reputation.html",
    "proof/static/style.css",
    "proof/static/match.css",
    "proof/static/match.js",
    "docs/translation.zip",
    "docs/translation-v1.zip",
]
if __name__ == "__main__":
    manifest = [
        {
            "file": f,
            "data": base64.b64encode(Path(f).read_bytes()).decode(),
            "encoding": "base64",
        }
        for f in FILES
    ]
    manifest.extend(
        [
            {
                "file": "requirements.txt",
                "data": "fastapi>=0.115,<1\ncryptography>=44\npypdf>=5\njinja2>=3.1\nhttpx>=0.28\npydantic>=2.10\n",
            },
            {
                "file": "vercel.json",
                "data": json.dumps(
                    {
                        "rewrites": [{"source": "/(.*)", "destination": "/api/index"}],
                        "functions": {
                            "api/index.py": {
                                "includeFiles": "{docs/*.zip,proof/templates/**,proof/static/**}"
                            }
                        },
                    }
                ),
            },
        ]
    )
    print(json.dumps(manifest))
