"""
Gmail login check. Sends NO email and never prints the password.
Copy to the project root (next to .env), then:  uv run python check_email.py
"""
import os
import smtplib
import ssl

from dotenv import load_dotenv

load_dotenv(".env", override=True)
user = os.getenv("SMTP_USER", "").strip()
password = os.getenv("SMTP_PASSWORD", "").replace(" ", "").strip()

print("SMTP_USER  :", user)
print("EMAIL_FROM :", os.getenv("EMAIL_FROM"))
print("Password   :", len(password), "characters, only plain letters:", password.isascii() and password.isalpha())


def connect(port):
    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context, timeout=30)
    else:
        server = smtplib.SMTP("smtp.gmail.com", port, timeout=30)
        server.starttls(context=context)
    server.ehlo()
    return server


def attempt(label, port, method, pwd):
    try:
        server = connect(port)
        issuer = dict(item[0] for item in server.sock.getpeercert()["issuer"])
        server.user, server.password = user, pwd
        code, reply = server.auth(method, getattr(server, "auth_" + method.lower().replace("-", "_")))
        result = f"{code} {reply.decode(errors='replace')[:120]}"
        server.close()
    except Exception as exc:
        issuer = locals().get("issuer", {})
        result = f"{type(exc).__name__}: {str(exc)[:200]}"
    print(f"\n[{label}] port {port} {method}")
    print("  certificate from:", issuer.get("organizationName", "?"))
    print("  result          :", result)


attempt("real password", 465, "PLAIN", password)
attempt("real password", 587, "LOGIN", password)
attempt("wrong password on purpose", 587, "PLAIN", "aaaabbbbccccdddd")
