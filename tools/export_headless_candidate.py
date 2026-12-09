"""Export the approved PTC runtime source with an explicit allowlist."""

import argparse
import hashlib
import subprocess
from pathlib import Path

BASELINE = "fb31a0e730554df38463fb5d2b7bdde3a8638ab7"
ROOT = Path(__file__).resolve().parents[1]
FILES = sorted(
    [
        "LICENSE",
        "server.py",
        "requirements-tls.txt",
        "game/__init__.py",
        "game/contact_queries.py",
        "game/pilot_limits.py",
    ]
    + [
        f"distributed/{filename}"
        for filename in (
            "__init__.py",
            "access.py",
            "admission.py",
            "arrival_collision.json",
            "arrival_projection.json",
            "catalog.py",
            "characters.py",
            "collision.py",
            "limits.py",
            "protocol.py",
            "reconciliation.py",
            "revocation.py",
            "server.py",
            "telemetry.py",
            "tls.py",
            "validation.py",
            "world.py",
        )
    ]
    + [
        f"assets/worlds/arrival/{name}.json"
        for name in (
            "characters",
            "item_products",
            "objects",
            "recovery",
            "world",
        )
    ]
    + [
        f"docs/{name}.md"
        for name in (
            "PTC_RUNTIME_CREDENTIALS",
            "PTC_RESOURCE_LIMITS",
            "PTC_PROTOCOL_V3",
            "PTC_HEADLESS_COLLISION",
            "PTC_SECURITY_TELEMETRY",
        )
    ]
)


def export(output):
    output = output.resolve()
    if output.is_relative_to(ROOT):
        raise ValueError("Export must be outside the checkout")
    output.mkdir(mode=0o700)
    manifest = output / "source.sha256"
    with manifest.open("w", encoding="ascii", newline="\n") as stream:
        for path in FILES:
            content = subprocess.check_output(["git", "show", f"{BASELINE}:{path}"], cwd=ROOT)
            stream.write(f"{hashlib.sha256(content).hexdigest()}  {path}\n")
    archive = output / "ptc-headless-source.tar"
    with archive.open("wb") as stream:
        subprocess.run(
            ["git", "archive", "--format=tar", BASELINE, "--", *FILES],
            cwd=ROOT,
            stdout=stream,
            check=True,
        )
    for item in (manifest, archive):
        with item.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        print(f"{digest}  {item.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new directory outside the checkout")
    export(parser.parse_args().output)
