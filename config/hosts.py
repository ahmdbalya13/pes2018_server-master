import sys
import ctypes
from config.config import PES2018_DOMAINS, get_local_lan_ip


def is_admin():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def modify_hosts(target_ip=None):
    """Add PES 2018 domain redirects to Windows hosts file (for local PC testing only; PS3 uses DNS)."""
    if not is_admin():
        print("This script needs admin rights!")
        sys.exit(1)

    target_ip = target_ip or get_local_lan_ip()
    hosts_path = r"C:\Windows\System32\drivers\etc\hosts"
    hosts_entries = [f"{target_ip} {domain}" for domain in PES2018_DOMAINS]

    print(f"Adding PES 2018 server redirects ({target_ip}) to hosts file...")

    try:
        with open(hosts_path, 'r+', encoding='utf-8') as f:
            content = f.read()
            for entry in hosts_entries:
                if entry not in content:
                    f.write(f"\n{entry}")
        print("Hosts file updated successfully!")
    except Exception as e:
        print(f"Error updating hosts file: {e}")


if __name__ == "__main__":
    modify_hosts()
