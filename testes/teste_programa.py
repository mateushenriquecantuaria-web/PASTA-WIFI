"""Abre o programa e testa pelo Chrome: código, digital simulada, envio e download.

Uso: python testes/teste_programa.py COMANDO...   (ex.: dist/PastaWiFi.exe)
No Windows, confere também se a janela abriu.
"""
import os, re, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright

base = Path(tempfile.mkdtemp())
log = base / "log.txt"
env = {**os.environ, "PASTAWIFI_PASTA": str(base / "pasta"), "PASTAWIFI_DADOS": str(base / "dados"),
       "PASTAWIFI_REGISTRO": str(log)}
proc = subprocess.Popen(sys.argv[1:], env=env)
texto = lambda: log.read_text("utf-8", "replace") if log.exists() else ""
try:
    for _ in range(60):
        if "Deixe esta janela" in texto() or proc.poll() is not None:
            break
        time.sleep(1)
    assert "Deixe esta janela" in texto(), "não iniciou:\n" + texto()
    if os.name == "nt":
        import ctypes
        assert ctypes.windll.user32.FindWindowW(None, "PastaWiFi"), "a janela não abriu"
        assert "Sem janela" not in texto(), texto()
    codigo = re.findall(r"aparelho:\s+(\d{4} \d{4})", texto())[-1]
    enviado = base / "ação.bin"
    enviado.write_bytes(os.urandom(5_000_000))
    # Confia no certificado antes de abrir o Chrome, que só lê a lista ao iniciar.
    confiar = os.environ.get("CONFIAR")
    if confiar:
        subprocess.run(confiar.replace("{ca}", str(base / "dados" / "ca.crt")), shell=True, check=True)
    proxy = os.environ.get("HTTPS_PROXY")
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel=os.environ.get("CANAL"), args=[
            "--host-resolver-rules=MAP pastawifi.local 127.0.0.1"],
            proxy={"server": proxy, "bypass": "pastawifi.local"} if proxy else None)
        p = b.new_page()
        p.set_default_timeout(15000)
        cdp = p.context.new_cdp_session(p)
        cdp.send("WebAuthn.enable")
        cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
            "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
            "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
        p.goto("https://pastawifi.local:8443")
        p.fill("#cod", codigo)
        p.click("text=Entrar com código")
        p.click("#bAtivar")
        p.wait_for_selector("#aps .it")
        p.set_input_files("#arq", enviado)
        p.wait_for_selector("text=1 arquivo enviado")
        with p.expect_download() as d:
            p.click("text=Baixar")
        assert Path(d.value.path()).read_bytes() == enviado.read_bytes(), "download diferente"
        assert p.evaluate("fetch('/icones/192.png').then(r => r.ok)"), "ícone faltando"
        p.click("#bSair")
        p.click("#bBio")
        p.wait_for_selector("#app:not([hidden])")
        b.close()
    assert "Traceback" not in texto(), texto()
    print("OK: código, digital, envio, download e novo login")
finally:
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()
