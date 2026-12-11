"""Start the MOSN Salon Assistant on this laptop.

    python run.py              # HTTPS on port 8443 (self-signed certificate, SRS NFR-SEC-03)
    python run.py --http       # plain HTTP on port 8000 (simpler for a quick demo)
    python run.py --reset-demo # delete all data and start again from the clean demo accounts
    python run.py --clean      # remove all bookings/messages/history before a demo (keeps accounts, designs, AI model)
"""
import argparse
import ipaddress
import os
import shutil
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if not info[4][0].startswith("127."):
                ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ips)


def ensure_cert(cert_dir: Path, ips):
    """Create (or refresh) a self-signed certificate that covers localhost and this laptop's Wi-Fi address."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    cert_dir.mkdir(parents=True, exist_ok=True)
    crt, key = cert_dir / "mosn.crt", cert_dir / "mosn.key"
    wanted = set(ips) | {"127.0.0.1"}
    if crt.exists() and key.exists():
        cert = x509.load_pem_x509_certificate(crt.read_bytes())
        try:
            have = {str(i) for i in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)}
        except x509.ExtensionNotFound:
            have = set()
        if wanted <= have and cert.not_valid_after_utc > datetime.now(timezone.utc) + timedelta(days=7):
            return str(crt), str(key)
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "MOSN Salon (local)")])
    san = [x509.DNSName("localhost")] + [x509.IPAddress(ipaddress.ip_address(i)) for i in sorted(wanted)]
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(san), critical=False).sign(k, hashes.SHA256()))
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return str(crt), str(key)


def main():
    ap = argparse.ArgumentParser(description="MOSN Salon Assistant")
    ap.add_argument("--http", action="store_true", help="use plain HTTP instead of HTTPS")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--host", default="0.0.0.0", help="0.0.0.0 = reachable from phones on the same Wi-Fi")
    ap.add_argument("--reset-demo", action="store_true", help="delete all data and start again from the clean demo accounts")
    ap.add_argument("--clean", action="store_true", help="remove all bookings, messages and history (keeps accounts, services, designs, AI model)")
    ap.add_argument("--sample-history", action="store_true", help="with --reset-demo: also load ~100 days of fictional past bookings")
    ap.add_argument("--fallback", action="store_true", help="run without Ollama (rule-based AI fallbacks only)")
    args = ap.parse_args()

    if args.fallback:
        os.environ["MOSN_AI_FALLBACK"] = "1"
    from app import config
    if args.reset_demo:
        answer = input("This deletes ALL salon data in the 'data' folder and reloads the demo data. Type YES to continue: ")
        if answer.strip() != "YES":
            print("Cancelled.")
            return
        for p in (config.DB_PATH, Path(str(config.DB_PATH) + "-wal"), Path(str(config.DB_PATH) + "-shm")):
            p.unlink(missing_ok=True)
        shutil.rmtree(config.FILES_DIR, ignore_errors=True)
        shutil.rmtree(config.DESIGNS_DIR, ignore_errors=True)
        config.FILES_DIR.mkdir(parents=True, exist_ok=True)
        config.DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
        if args.sample_history:
            os.environ["MOSN_SAMPLE_HISTORY"] = "1"
        print("Demo data will be reloaded on start.")
    if args.clean:
        answer = input("This removes ALL bookings, deposits, quotes, visit notes, messages, chat history and logs. "
                       "Accounts, services, designs and the AI model stay. Type YES to continue: ")
        if answer.strip() != "YES":
            print("Cancelled.")
            return
        from app import db, seed as seed_mod
        db.init_db()
        seed_mod.clean()
        print("Done – the salon starts with no past entries.")

    import uvicorn
    ips = lan_ips()
    port = args.port or (8000 if args.http else 8443)
    scheme = "http" if args.http else "https"
    ssl = {}
    if not args.http:
        crt, key = ensure_cert(config.CERT_DIR, ips)
        ssl = {"ssl_certfile": crt, "ssl_keyfile": key}

    from app import db, llm
    db.init_db()                     # first run: create the tables before reading settings
    st = llm.status(force=True)
    line = "=" * 66
    print(f"\n{line}\n  MOSN Salon Assistant\n{line}")
    print(f"  On this laptop : {scheme}://localhost:{port}")
    for ip in ips:
        print(f"  On your phone  : {scheme}://{ip}:{port}   (same Wi-Fi)")
    if not args.http:
        print("  The certificate is self-signed: tap 'Advanced' > 'Proceed' the first time.")
    if st.get("forced_fallback"):
        print("  AI mode        : rule-based fallback (started with --fallback)")
    elif st["chat_ready"]:
        print(f"  AI mode        : local model ready ({llm.settings()['chat_model']})")
    elif st["reachable"]:
        print(f"  AI mode        : Ollama is running but model '{llm.settings()['chat_model']}' is missing -> run: ollama pull {llm.settings()['chat_model']}")
    else:
        print("  AI mode        : Ollama not found -> rule-based fallback (install Ollama for full AI)")
    print(f"  Demo logins    : owner@mosn.local / Owner@1234   farah@mosn.local / Staff@1234\n"
          f"                   aisyah@example.com / Client@1234   admin@mosn.local / Admin@1234")
    print(f"  Stop           : press Ctrl+C\n{line}\n")
    os.chdir(ROOT / "backend")
    uvicorn.run("app.main:app", host=args.host, port=port, log_level="warning", **ssl)


if __name__ == "__main__":
    main()
