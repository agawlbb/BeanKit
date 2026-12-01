"""Offline provisioning. Credentials are written privately, never printed."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets


def private_write(path, text):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(text)


def initialize(directory, public_url, ha_url):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    config_path = directory / "beankit.json"
    if config_path.exists():
        raise ValueError("BeanKit is already configured")
    credential = secrets.token_hex(32)
    private_write(directory / "owner-setup", credential + "\n")
    config = {"public_url": public_url, "private_dir": str(directory.resolve()), "ha_url": ha_url,
              "ha_token_file": str(directory.resolve() / "ha-token"),
              "setup_credential_hash": hashlib.sha256(credential.encode()).hexdigest(),
              "apns": {"enabled": False}, "services": {}}
    private_write(config_path, json.dumps(config, indent=2) + "\n")


def service(directory, name, watches, capabilities):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name) or not watches or any(not re.fullmatch(r"[a-f0-9]{32}", watch) for watch in watches):
        raise ValueError("Invalid service or watch ID")
    if not capabilities or not set(capabilities) <= {"notifications", "data:flights", "selection"}:
        raise ValueError("Invalid service capabilities")
    directory = Path(directory)
    path = directory / "beankit.json"
    config = json.loads(path.read_text())
    if name in config["services"]:
        raise ValueError("Service already configured")
    credential = secrets.token_hex(32)
    private_write(directory / (name + "-token"), credential + "\n")
    config["services"][name] = {"credential_hash": hashlib.sha256(credential.encode()).hexdigest(), "watch_ids": watches, "capabilities": capabilities}
    temporary = directory / "beankit.json.new"
    private_write(temporary, json.dumps(config, indent=2) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--public-url", required=True)
    init.add_argument("--ha-url", required=True)
    producer = commands.add_parser("service")
    producer.add_argument("name")
    producer.add_argument("--watch-id", action="append", required=True)
    producer.add_argument("--capability", action="append", required=True)
    args = parser.parse_args()
    if args.command == "init":
        initialize(args.private_dir, args.public_url, args.ha_url)
    else:
        service(args.private_dir, args.name, args.watch_id, args.capability)
    print("Private configuration written. Credentials were not printed.")


if __name__ == "__main__":
    main()
