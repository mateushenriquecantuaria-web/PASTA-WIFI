"""PastaWiFi - pasta compartilhada pelo Wi-Fi, com login por digital ou rosto."""
import asyncio, datetime as dt, hmac, io, ipaddress, json, mimetypes, os, re
import secrets, shutil, socket, ssl, sys, time
from collections import deque
from pathlib import Path
from urllib.parse import quote

import ifaddr
import qrcode
import webauthn
from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorAttachment, AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
    ResidentKeyRequirement, UserVerificationRequirement)
from zeroconf import ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

# ---------------------------------------------------------------- configuração
PASTA = Path(os.environ.get("PASTAWIFI_PASTA", Path.home() / "PastaWiFi")).resolve()
DADOS = Path(os.environ.get("PASTAWIFI_DADOS", Path.home() / ".pastawifi")).resolve()
HOST, PORTA, PORTA_INSTALAR = "pastawifi.local", 8443, 8080
ORIGEM = f"https://{HOST}:{PORTA}"
SESSAO_SEGUNDOS = 60 * 60  # sai sozinho após 1 h sem uso
REDES = [ipaddress.ip_network(r) for r in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
# Nomes que o Windows (e o Linux) dão à rede criada pelo celular no cabo USB.
REDE_USB = re.compile(r"remote ndis|usb ?ncm|apple mobile device|^usb\d", re.I)
REDE_VIRTUAL = re.compile(r"hyper-v|virtual|vmware|wsl|docker|tap-|wireguard|^(veth|br-|lo)", re.I)
VER_NO_NAVEGADOR = {"image/jpeg", "image/png", "image/gif", "image/webp", "video/mp4",
                    "video/webm", "audio/mpeg", "audio/mp4", "application/pdf", "text/plain"}

ICONES = Path(__file__).resolve().parent / "icones"
PUBLICOS = {"/", "/app.webmanifest", "/sw.js", "/icones/192.png", "/icones/512.png"}  # sem login

sessoes = {}   # token -> {"ate", "aparelho", "desafio"}
desafios = {}  # id -> (desafio, validade)
codigo = {"valor": "", "erros": 0, "bloqueado_ate": 0.0}
# O que a janela mostra. Só o servidor escreve aqui (fora os avisos).
estado = {"pronto": False, "loop": None, "ip": "", "usb": [], "fp": "", "aparelhos": {},
          "eventos": deque(maxlen=50)}


def avisar(texto):
    estado["eventos"].append(f"{time.strftime('%H:%M')}  {texto}")
    print("  " + texto, flush=True)


def meu_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("8.8.8.8", 80))  # UDP: não envia nada, só escolhe a placa de rede
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def ip_local(ip):
    return any(ipaddress.ip_address(ip) in r for r in REDES)


def enderecos():
    """Devolve (IP no Wi-Fi, [IPs pelo cabo USB])."""
    usb, outros = [], []
    for placa in ifaddr.get_adapters():
        for ip in (i.ip for i in placa.ips if isinstance(i.ip, str) and ip_local(i.ip)):
            if REDE_USB.search(placa.nice_name):
                usb.append(ip)
            elif not REDE_VIRTUAL.search(placa.nice_name):
                outros.append(ip)
    rota = meu_ip()
    # Com o cabo ligado, o Windows pode preferir a rede USB; o .local continua no Wi-Fi.
    return (outros[0] if rota in usb and outros else rota), sorted(usb)


def gravar_privado(arquivo, dados):
    temp = arquivo.with_suffix(".tmp")
    temp.unlink(missing_ok=True)
    modo = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(temp, modo, 0o600), "wb") as f:
        f.write(dados)
    os.replace(temp, arquivo)


# ---------------------------------------------------------------- certificados
def pem_chave(chave):
    return chave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


def montar_cert(nome, emissor, publica, dias):
    agora = dt.datetime.now(dt.timezone.utc)
    return (x509.CertificateBuilder().subject_name(nome).issuer_name(emissor)
            .public_key(publica).serial_number(x509.random_serial_number())
            .not_valid_before(agora - dt.timedelta(days=1))
            .not_valid_after(agora + dt.timedelta(days=dias)))


def carregar_ca():
    arq_ca, arq_chave = DADOS / "ca.crt", DADOS / "ca.key"
    if arq_ca.exists() and arq_chave.exists():
        ca = x509.load_pem_x509_certificate(arq_ca.read_bytes())
        chave_ca = serialization.load_pem_private_key(arq_chave.read_bytes(), None)
    else:
        chave_ca = ec.generate_private_key(ec.SECP256R1())
        nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "PastaWiFi (minha rede)")])
        uso = dict.fromkeys(("digital_signature", "content_commitment", "key_encipherment",
                             "data_encipherment", "key_agreement", "encipher_only",
                             "decipher_only"), False)
        # NameConstraints: só vale para pastawifi.local e IPs de rede local.
        # Mesmo se a chave vazar, não serve para falsificar sites da internet.
        permitido = [x509.DNSName(HOST)] + [x509.IPAddress(r) for r in REDES]
        ca = (montar_cert(nome, nome, chave_ca.public_key(), 3650)
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(key_cert_sign=True, crl_sign=True, **uso), critical=True)
              .add_extension(x509.NameConstraints(permitido, None), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(chave_ca.public_key()), False)
              .sign(chave_ca, hashes.SHA256()))
        gravar_privado(arq_chave, pem_chave(chave_ca))
        gravar_privado(arq_ca, ca.public_bytes(serialization.Encoding.PEM))

    return ca, chave_ca


def emitir_certificado(ctx, ca, chave_ca, ips):
    """Cria o certificado do site para os IPs atuais e passa a usá-lo."""
    chave = ec.generate_private_key(ec.SECP256R1())
    nomes = [x509.DNSName(HOST)] + [x509.IPAddress(ipaddress.ip_address(i))
                                    for i in ips if ip_local(i)]
    cert = (montar_cert(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)]),
                        ca.subject, chave.public_key(), 397)
            .add_extension(x509.SubjectAlternativeName(nomes), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                chave_ca.public_key()), False)
            .sign(chave_ca, hashes.SHA256()))
    gravar_privado(DADOS / "site.pem",
                   pem_chave(chave) + cert.public_bytes(serialization.Encoding.PEM))
    ctx.load_cert_chain(DADOS / "site.pem")


# ---------------------------------------------------------------- aparelhos e sessões
def ler_aparelhos():
    arq = DADOS / "aparelhos.json"
    return json.loads(arq.read_text("utf-8")) if arq.exists() else {}


def salvar_aparelhos(aparelhos):
    gravar_privado(DADOS / "aparelhos.json",
                   json.dumps(aparelhos, ensure_ascii=False, indent=1).encode())
    estado["aparelhos"] = aparelhos


def tirar_aparelho(ident):
    aparelhos = ler_aparelhos()
    if aparelhos.pop(ident, None):
        salvar_aparelhos(aparelhos)
        for t in [t for t, s in sessoes.items() if s["aparelho"] == ident]:
            del sessoes[t]
        avisar("Aparelho removido.")


def novo_codigo():
    codigo.update(valor=f"{secrets.randbelow(10**8):08d}", erros=0)
    print(f"\n  CÓDIGO para liberar um aparelho:  {codigo['valor'][:4]} {codigo['valor'][4:]}\n",
          flush=True)


def erro(status, texto):
    return web.json_response({"erro": texto}, status=status)


def abrir_sessao(aparelho=None):
    agora = time.time()
    for t in [t for t, s in sessoes.items() if s["ate"] < agora]:
        del sessoes[t]
    token = secrets.token_urlsafe(32)
    sessoes[token] = {"ate": agora + SESSAO_SEGUNDOS, "aparelho": aparelho, "desafio": None}
    r = web.json_response({"ok": True})
    r.set_cookie("__Host-sessao", token, secure=True, httponly=True, samesite="Strict", path="/")
    return r


async def ler_json(req):
    try:
        d = await req.json()
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise web.HTTPBadRequest(text="Pedido inválido.")
    return d


@web.middleware
async def seguranca(req, handler):
    if req.host not in req.app["hosts"]:
        return erro(421, "Endereço desconhecido.")
    if req.method == "POST" and req.headers.get("Origin") != f"https://{req.host}":
        return erro(403, "Origem não permitida.")
    s = sessoes.get(req.cookies.get("__Host-sessao", ""))
    if s and s["ate"] < time.time():
        s = None
    if s:
        s["ate"] = time.time() + SESSAO_SEGUNDOS
    elif req.path not in PUBLICOS and not req.path.startswith("/entrar/"):
        return erro(401, "Entre de novo.")
    req["sessao"] = s
    r = await handler(req)
    if not r.prepared:
        r.headers.setdefault("Cache-Control", "no-store")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["X-Frame-Options"] = "DENY"
    return r


# ---------------------------------------------------------------- login
async def entrar_codigo(req):
    if time.time() < codigo["bloqueado_ate"]:
        return erro(429, "Muitas tentativas. Espere 1 minuto.")
    digitado = re.sub(r"\D", "", str((await ler_json(req)).get("codigo", "")))
    if not hmac.compare_digest(digitado.encode(), codigo["valor"].encode()):
        codigo["erros"] += 1
        if codigo["erros"] >= 5:
            codigo["bloqueado_ate"] = time.time() + 60
            avisar("5 códigos errados seguidos. Código trocado.")
            novo_codigo()
        return erro(403, "Código errado. Veja o código na tela do PC.")
    avisar(f"Aparelho liberado pelo código ({req.remote}).")
    novo_codigo()  # cada código só serve uma vez
    return abrir_sessao()


async def bio_opcoes(req):
    aparelhos = ler_aparelhos()
    if not aparelhos:
        return erro(404, "Nenhum aparelho cadastrado. Entre com o código do PC.")
    pedido = (await ler_json(req)).get("id")
    ids = [pedido] if pedido in aparelhos else list(aparelhos)
    op = webauthn.generate_authentication_options(
        rp_id=HOST, user_verification=UserVerificationRequirement.REQUIRED,
        allow_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(i)) for i in ids])
    agora = time.time()
    for k in [k for k, v in desafios.items() if v[1] < agora]:
        del desafios[k]
    if len(desafios) > 500:
        return erro(429, "Muitas tentativas. Espere um pouco.")
    chave = secrets.token_urlsafe(16)
    desafios[chave] = (op.challenge, agora + 120)
    return web.json_response({"desafio": chave, "opcoes": json.loads(webauthn.options_to_json(op))})


async def bio_entrar(req):
    d = await ler_json(req)
    desafio, ate = desafios.pop(d.get("desafio"), (None, 0))
    aparelhos = ler_aparelhos()
    cred = d.get("credencial") or {}
    ap = aparelhos.get(cred.get("id"))
    if not desafio or ate < time.time() or not ap:
        return erro(403, "Aparelho não reconhecido. Entre com o código do PC.")
    try:
        v = webauthn.verify_authentication_response(
            credential=cred, expected_challenge=desafio, expected_rp_id=HOST,
            expected_origin=ORIGEM, credential_public_key=base64url_to_bytes(ap["chave"]),
            credential_current_sign_count=ap["contador"], require_user_verification=True)
    except Exception:
        return erro(403, "Digital ou rosto não confirmado.")
    ap.update(contador=v.new_sign_count, ultimo=time.strftime("%d/%m/%Y %H:%M"))
    salvar_aparelhos(aparelhos)
    return abrir_sessao(cred["id"])


async def cadastro_opcoes(req):
    op = webauthn.generate_registration_options(
        rp_id=HOST, rp_name="PastaWiFi", user_name="PastaWiFi", user_id=secrets.token_bytes(16),
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.REQUIRED))
    req["sessao"]["desafio"] = op.challenge
    return web.json_response(json.loads(webauthn.options_to_json(op)))


async def cadastro_salvar(req):
    d = await ler_json(req)
    desafio, req["sessao"]["desafio"] = req["sessao"]["desafio"], None
    if not desafio:
        return erro(400, "Tente de novo.")
    try:
        v = webauthn.verify_registration_response(
            credential=d["credencial"], expected_challenge=desafio, expected_rp_id=HOST,
            expected_origin=ORIGEM, require_user_verification=True)
    except Exception:
        return erro(400, "Não foi possível cadastrar a digital ou o rosto.")
    aparelhos, ident = ler_aparelhos(), bytes_to_base64url(v.credential_id)
    aparelhos[ident] = {"nome": str(d.get("nome") or "Aparelho")[:40],
                        "chave": bytes_to_base64url(v.credential_public_key),
                        "contador": v.sign_count, "ultimo": time.strftime("%d/%m/%Y %H:%M")}
    salvar_aparelhos(aparelhos)
    req["sessao"]["aparelho"] = ident
    return web.json_response({"id": ident})


async def listar_aparelhos(req):
    return web.json_response([{"id": i, "nome": a["nome"], "ultimo": a["ultimo"],
                               "este": i == req["sessao"]["aparelho"]}
                              for i, a in ler_aparelhos().items()])


async def remover_aparelho(req):
    tirar_aparelho((await ler_json(req)).get("id"))
    return web.json_response({"ok": True})


async def sair(req):
    sessoes.pop(req.cookies.get("__Host-sessao"), None)
    r = web.json_response({"ok": True})
    r.del_cookie("__Host-sessao", path="/", secure=True)
    return r


# ---------------------------------------------------------------- arquivos
def caminho(rel):
    """Converte o caminho pedido e garante que ele não sai da pasta compartilhada."""
    try:
        p = (PASTA / rel).resolve()
        partes = p.relative_to(PASTA).parts
    except (ValueError, OSError):
        raise web.HTTPForbidden(text="Caminho não permitido.")
    if any(x.startswith(".") for x in partes):
        raise web.HTTPForbidden(text="Caminho não permitido.")
    return p


def nome_limpo(nome):
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nome).strip(" .")
    base, ext = os.path.splitext(nome)
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", nome.split(".")[0].strip()):
        base = "_" + base
    return (base[:150] + ext[:20]) or "arquivo"


def sem_repetir(destino):
    n, livre = 1, destino
    while livre.exists():
        livre = destino.with_name(f"{destino.stem} ({n}){destino.suffix}")
        n += 1
    return livre


async def listar(req):
    p = caminho(req.query.get("p", ""))
    if not p.is_dir():
        return erro(404, "Pasta não encontrada.")
    itens = []
    for f in p.iterdir():
        try:
            if not f.name.startswith("."):
                st = f.stat()
                itens.append({"nome": f.name, "pasta": f.is_dir(), "tam": st.st_size,
                              "data": st.st_mtime,
                              "ver": mimetypes.guess_type(f.name)[0] in VER_NO_NAVEGADOR})
        except OSError:
            pass
    itens.sort(key=lambda i: (not i["pasta"], -i["data"]))
    return web.json_response(itens)


async def baixar(req):
    p = caminho(req.query.get("p", ""))
    if not p.is_file():
        return erro(404, "Arquivo não encontrado.")
    tipo = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    ver = "ver" in req.query and tipo in VER_NO_NAVEGADOR
    return web.FileResponse(p, headers={
        "Content-Type": tipo if ver else "application/octet-stream",
        "Content-Disposition": f"{'inline' if ver else 'attachment'}; filename*=UTF-8''{quote(p.name)}"})


async def enviar(req):
    pasta = caminho(req.query.get("p", ""))
    if not pasta.is_dir():
        return erro(404, "Pasta não encontrada.")
    if (req.content_length or 0) > shutil.disk_usage(PASTA).free - 500 * 2**20:
        return erro(507, "Sem espaço no PC.")
    temp = PASTA / f".enviando-{secrets.token_hex(8)}"
    try:
        with open(temp, "wb") as f:
            async for bloco in req.content.iter_chunked(2**20):
                f.write(bloco)
        final = sem_repetir(pasta / nome_limpo(req.query.get("nome", "")))
        os.rename(temp, final)
    finally:
        temp.unlink(missing_ok=True)  # envio interrompido não deixa lixo
    avisar(f"Recebido: {final.name}")
    return web.json_response({"nome": final.name})


async def apagar(req):
    p = caminho((await ler_json(req)).get("p", ""))
    if p == PASTA or not p.exists():
        return erro(404, "Arquivo não encontrado.")
    lixeira = PASTA / ".lixeira"
    lixeira.mkdir(exist_ok=True)
    try:
        os.rename(p, sem_repetir(lixeira / p.name))
    except OSError:
        return erro(409, "O arquivo está aberto no PC.")
    return web.json_response({"ok": True})


# ---------------------------------------------------------------- páginas
CSS = """
:root{color-scheme:light dark;--f:#f3f5f4;--c:#fff;--t:#16211d;--s:#5b6b65;--b:#d6dedb;--a:#0b6b50;--n:#fff;--e:#b3261e}
@media(prefers-color-scheme:dark){:root{--f:#111715;--c:#1a2320;--t:#e8efec;--s:#9badA6;--b:#2e3b36;--a:#5fd0a8;--n:#06251b;--e:#ff9b93}}
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:var(--f);color:var(--t);font:16px/1.5 system-ui,sans-serif}
main{max-width:720px;margin:auto;padding:20px 16px 60px}h1{font-size:1.5rem;margin:0}h2{font-size:1.1rem}
button,.bt{font:inherit;font-weight:600;min-height:44px;padding:9px 16px;border-radius:10px;border:1px solid var(--b);background:var(--c);color:var(--t);cursor:pointer;text-decoration:none;display:inline-block}
.p{background:var(--a);border-color:var(--a);color:var(--n)}.l{width:100%;text-align:center}
input[type=text]{font:inherit;font-size:1.3rem;letter-spacing:.1em;width:100%;padding:10px;border-radius:10px;border:1px solid var(--b);background:var(--c);color:var(--t);margin:6px 0 10px}
.cx{background:var(--c);border:1px solid var(--b);border-radius:14px;padding:16px;margin:16px 0}
.tp{display:flex;justify-content:space-between;align-items:center;gap:8px}
.s{color:var(--s);font-size:.9rem}#msg{color:var(--e);min-height:1.5em}
.it{display:flex;align-items:center;gap:8px;padding:10px 0;border-bottom:1px solid var(--b)}.it:last-child{border:0}
.nm{flex:1;min-width:0;overflow-wrap:anywhere}.nm a,.nm button{color:inherit;font-weight:600}
.lk{border:0;background:none;padding:0;text-align:left;min-height:0}
progress{width:100%;accent-color:var(--a)}.solta{outline:3px dashed var(--a)}code{overflow-wrap:anywhere}
"""
PAGINA = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PastaWiFi</title>
<link rel="manifest" href="/app.webmanifest"><link rel="icon" href="/icones/192.png">
<link rel="apple-touch-icon" href="/icones/192.png"><meta name="theme-color" content="#0b6b50">
<style nonce="@N@">@CSS@</style><main>
<section id="login" hidden><h1>PastaWiFi</h1><p class="s">Entre para ver os arquivos.</p>
<div class="cx" id="cxBio"><button class="p l" id="bBio">Entrar com digital ou rosto</button></div>
<form class="cx" id="fCod"><label for="cod">Código que aparece na tela do PC</label>
<input type="text" id="cod" inputmode="numeric" autocomplete="off" maxlength="9" placeholder="0000 0000" required>
<button class="l">Entrar com código</button></form></section>
<p id="msg" role="alert"></p>
<div class="cx" id="cxInst" hidden><p>Tenha o PastaWiFi junto dos seus aplicativos.</p>
<button class="l" id="bInst">Instalar aplicativo</button></div>
<section id="app" hidden><div class="tp"><h1>PastaWiFi</h1><button id="bSair">Sair</button></div>
<div class="cx" id="cxAtivar" hidden><p>Na próxima vez, entre sem código.</p>
<button class="p l" id="bAtivar">Ativar digital ou rosto neste aparelho</button></div>
<div class="cx" id="solta"><button class="p l" id="bEnv">Enviar arquivos</button>
<input type="file" id="arq" multiple hidden><p class="s" id="st">No computador, você também pode arrastar os arquivos para cá.</p>
<progress id="pg" max="1" value="0" hidden></progress></div>
<div class="cx"><div class="tp"><button id="bVoltar" hidden>Voltar</button><span class="s nm" id="onde"></span><button id="bAt">Atualizar</button></div><div id="lista"></div></div>
<div class="cx"><h2>Aparelhos com digital ou rosto</h2><div id="aps"></div></div></section></main>
<script nonce="@N@">
const HOST="@HOST@",$=i=>document.getElementById(i),msg=t=>$("msg").textContent=t||"";
let dir="";
const bio=location.hostname===HOST&&!!window.PublicKeyCredential;
const b2u=b=>btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\\+/g,"-").replace(/\\//g,"_").replace(/=/g,"");
const u2b=s=>Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0));
async function api(u,d){const r=await fetch(u,d===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)});
 const j=await r.json().catch(()=>({erro:"Erro no PC."}));if(r.status===401)telaLogin();if(!r.ok)throw Error(j.erro);return j}
const tenta=f=>async e=>{e&&e.preventDefault();msg();try{await f(e)}catch(x){msg(x.name==="NotAllowedError"?"Cancelado ou não reconhecido. Tente de novo.":x.message)}};
function el(t,txt,p){const e=document.createElement(t);if(txt)e.textContent=txt;return Object.assign(e,p)}
function telaLogin(){$("app").hidden=true;$("login").hidden=false;$("cxBio").hidden=!bio}
async function telaApp(){$("login").hidden=true;$("app").hidden=false;await listar();await aparelhos()}
$("fCod").onsubmit=tenta(async()=>{await api("/entrar/codigo",{codigo:$("cod").value});$("cod").value="";await telaApp()});
$("bBio").onclick=tenta(async()=>{const r=await api("/entrar/bio-opcoes",{id:localStorage.cred||null}),o=r.opcoes;
 o.challenge=u2b(o.challenge);o.allowCredentials.forEach(c=>c.id=u2b(c.id));
 const c=await navigator.credentials.get({publicKey:o}),x=c.response;
 await api("/entrar/bio",{desafio:r.desafio,credencial:{id:c.id,rawId:b2u(c.rawId),type:c.type,response:{clientDataJSON:b2u(x.clientDataJSON),authenticatorData:b2u(x.authenticatorData),signature:b2u(x.signature)}}});
 localStorage.cred=c.id;await telaApp()});
$("bAtivar").onclick=tenta(async()=>{const o=await api("/cadastro/opcoes",{});
 o.challenge=u2b(o.challenge);o.user.id=u2b(o.user.id);
 const c=await navigator.credentials.create({publicKey:o}),x=c.response,u=navigator.userAgent;
 const nome=/iPhone|iPad/.test(u)?"iPhone/iPad":/Android/.test(u)?"Android":/Windows/.test(u)?"PC Windows":/Mac/.test(u)?"Mac":"Aparelho";
 const r=await api("/cadastro/salvar",{nome,credencial:{id:c.id,rawId:b2u(c.rawId),type:c.type,response:{clientDataJSON:b2u(x.clientDataJSON),attestationObject:b2u(x.attestationObject)}}});
 localStorage.cred=r.id;await aparelhos()});
$("bSair").onclick=tenta(async()=>{await api("/sair",{});telaLogin()});
const tam=n=>{let i=0;while(n>=1024&&i<4){n/=1024;i++}return n.toLocaleString("pt-BR",{maximumFractionDigits:1})+" "+["B","KB","MB","GB","TB"][i]};
async function listar(){const l=await api("/arquivos?p="+encodeURIComponent(dir)),L=$("lista");L.replaceChildren();
 $("onde").textContent=dir||"Todos os arquivos";$("bVoltar").hidden=!dir;
 if(!l.length)L.append(el("p","Nenhum arquivo aqui ainda.",{className:"s"}));
 for(const f of l){const p=dir?dir+"/"+f.nome:f.nome,u="/baixar?p="+encodeURIComponent(p),d=el("div","",{className:"it"}),n=el("div","",{className:"nm"});
  if(f.pasta)n.append(el("button","📁 "+f.nome,{className:"lk",onclick:tenta(()=>{dir=p;return listar()})}));
  else n.append(f.ver?el("a",f.nome,{href:u+"&ver",target:"_blank",rel:"noopener"}):el("span",f.nome),
   el("div",tam(f.tam)+" · "+new Date(f.data*1000).toLocaleString("pt-BR",{dateStyle:"short",timeStyle:"short"}),{className:"s"}));
  d.append(n);if(!f.pasta)d.append(el("a","Baixar",{className:"bt",href:u,download:f.nome}));
  d.append(el("button","Apagar",{onclick:tenta(async()=>{if(confirm("Mover “"+f.nome+"” para a lixeira?")){await api("/apagar",{p});await listar()}})}));L.append(d)}}
$("bAt").onclick=tenta(listar);$("bVoltar").onclick=tenta(()=>{dir=dir.split("/").slice(0,-1).join("/");return listar()});
async function aparelhos(){const l=await api("/aparelhos"),A=$("aps");A.replaceChildren();$("cxAtivar").hidden=!bio||l.some(a=>a.id===localStorage.cred);
 if(!l.length)A.append(el("p","Nenhum ainda.",{className:"s"}));
 for(const a of l){const d=el("div","",{className:"it"}),n=el("div",a.nome+(a.este?" (este)":""),{className:"nm"});n.append(el("div","Último acesso: "+a.ultimo,{className:"s"}));
  d.append(n,el("button","Remover",{onclick:tenta(async()=>{if(confirm("Remover este aparelho?")){await api("/aparelhos/remover",{id:a.id});await aparelhos()}})}));A.append(d)}}
const sobe=(f,i,n)=>new Promise((ok,no)=>{const x=new XMLHttpRequest();x.open("POST","/enviar?p="+encodeURIComponent(dir)+"&nome="+encodeURIComponent(f.name));
 x.upload.onprogress=e=>{$("pg").value=e.loaded/e.total;$("st").textContent="Enviando "+i+" de "+n+": "+f.name+" ("+Math.round(100*e.loaded/e.total)+"%)"};
 x.onload=()=>{if(x.status===200)return ok();let t="Falha no envio.";try{t=JSON.parse(x.responseText).erro}catch{}no(Error(t))};
 x.onerror=()=>no(Error("A conexão caiu durante o envio."));x.send(f)});
async function envia(fs){fs=[...fs];if(!fs.length||$("bEnv").disabled)return;$("bEnv").disabled=true;$("pg").hidden=false;let i=0;
 try{for(const f of fs)await sobe(f,++i,fs.length);$("st").textContent=i+(i>1?" arquivos enviados.":" arquivo enviado.")}
 catch(e){$("st").textContent="Envio interrompido.";throw e}
 finally{$("bEnv").disabled=false;$("pg").hidden=true;$("arq").value="";await listar()}}
$("bEnv").onclick=()=>$("arq").click();$("arq").onchange=tenta(e=>envia(e.target.files));
addEventListener("dragover",e=>{e.preventDefault();$("solta").classList.add("solta")});
addEventListener("dragleave",()=>$("solta").classList.remove("solta"));
addEventListener("drop",tenta(e=>{$("solta").classList.remove("solta");if(!$("app").hidden)return envia(e.dataTransfer.files)}));
let inst;addEventListener("beforeinstallprompt",e=>{e.preventDefault();inst=e;$("cxInst").hidden=false});
addEventListener("appinstalled",()=>$("cxInst").hidden=true);
$("bInst").onclick=tenta(async()=>{$("cxInst").hidden=true;await inst.prompt()});
if("serviceWorker"in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
@LOGADO@?tenta(telaApp)():telaLogin();
</script></html>"""
INSTALAR = """<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Instalar PastaWiFi</title><style>@CSS@</style><main>
<h1>Preparar este aparelho</h1><p class="s">Só precisa fazer uma vez. O certificado libera a digital e o rosto.</p>
<div class="cx"><h2>1. Baixe o certificado</h2><a class="bt p l" href="/pastawifi.crt">Baixar certificado</a></div>
<div class="cx"><h2>2. Instale</h2>
<p><b>Android:</b> Configurações → Segurança → Mais configurações → Criptografia e credenciais → Instalar um certificado → <b>Certificado CA</b> → escolha <code>pastawifi.crt</code>. O caminho muda um pouco em cada marca; pesquise “certificado CA” nas configurações.</p>
<p><b>iPhone:</b> abra pelo Safari, baixe, vá em Ajustes → Perfil Baixado → Instalar. Depois em Ajustes → Geral → Sobre → Confiança de Certificados, ative PastaWiFi.</p>
<p><b>Windows:</b> abra o arquivo → Instalar Certificado → Usuário Atual → “Autoridades de Certificação Raiz Confiáveis”. Feche e abra o Chrome.</p>
<p class="s">Confira se a impressão SHA-256 é igual à da tela do PC:<br><code>@FP@</code></p></div>
<div class="cx"><h2>3. Abra e salve nos favoritos</h2><a class="bt p l" href="@ORIGEM@">@ORIGEM@</a>
<p class="s">Não abriu? Use <a href="https://@IP@:@PORTA@">https://@IP@:@PORTA@</a>. Por esse endereço a entrada é só com o código.</p></div>
<div class="cx"><h2>Pelo cabo USB</h2><p>Ligue o cabo e ative no celular: <b>Android:</b> Configurações → Conexões → Roteador Wi-Fi e ancoragem → <b>Ancoragem USB</b>. <b>iPhone:</b> Ajustes → Acesso Pessoal. O endereço do cabo aparece na tela do PC; por ele, a entrada é só com o código.</p></div>
<div class="cx"><h2>4. Coloque o ícone no celular</h2>
<p><b>Android:</b> na página do PastaWiFi, toque em <b>Instalar aplicativo</b>. Se o botão não aparecer, use o menu ⋮ do Chrome → Adicionar à tela inicial → Instalar.</p>
<p><b>iPhone:</b> Compartilhar → Adicionar à Tela de Início.</p></div></main></html>"""


MANIFESTO = {
    "id": "/", "name": "PastaWiFi", "short_name": "PastaWiFi", "lang": "pt-BR",
    "description": "Arquivos do PC e do celular pelo Wi-Fi", "start_url": "/", "scope": "/",
    "display": "standalone", "background_color": "#0b6b50", "theme_color": "#0b6b50",
    "icons": [{"src": f"/icones/{t}.png", "sizes": f"{t}x{t}", "type": "image/png", "purpose": p}
              for t in (192, 512) for p in ("any", "maskable")]}
# Não guarda arquivos no celular: só mostra um aviso quando o PC não responde.
SW = """const AVISO=`<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PastaWiFi</title><style>@CSS@</style>
<main><h1>PC não encontrado</h1><div class="cx"><p>Confira se o PC está ligado, com o PastaWiFi aberto, e se este aparelho está no mesmo Wi-Fi.</p>
<a class="bt p l" href="/">Tentar de novo</a></div></main></html>`;
addEventListener("install",()=>skipWaiting());
addEventListener("activate",e=>e.waitUntil(clients.claim()));
addEventListener("fetch",e=>{if(e.request.mode==="navigate"&&new URL(e.request.url).pathname==="/")
 e.respondWith(fetch(e.request).catch(()=>new Response(AVISO,{headers:{"Content-Type":"text/html;charset=utf-8"}})))});
"""


def trocar(texto, **v):
    for k, x in v.items():
        texto = texto.replace(f"@{k}@", x)
    return texto


async def pagina(req):
    n = secrets.token_urlsafe(16)
    r = web.Response(content_type="text/html", text=trocar(
        PAGINA, N=n, CSS=CSS, HOST=HOST, LOGADO="true" if req["sessao"] else "false"))
    r.headers["Content-Security-Policy"] = (
        f"default-src 'none';script-src 'nonce-{n}';style-src 'nonce-{n}';connect-src 'self';"
        "img-src 'self';manifest-src 'self';worker-src 'self';"
        "base-uri 'none';form-action 'self';frame-ancestors 'none'")
    return r


async def manifesto(_):
    return web.json_response(MANIFESTO, content_type="application/manifest+json")


async def service_worker(_):
    return web.Response(text=trocar(SW, CSS=CSS), content_type="text/javascript")


async def icone(req):
    return web.FileResponse(ICONES / f"{req.match_info['tam']}.png")


# ---------------------------------------------------------------- início
def desenhar_qr(link):
    desenho, qr = io.StringIO(), qrcode.QRCode(border=2)
    qr.add_data(link)
    qr.print_ascii(out=desenho, invert=True)
    return desenho.getvalue()


async def anunciar(ip):
    zc = AsyncZeroconf()
    await zc.async_register_service(ServiceInfo(
        "_https._tcp.local.", "PastaWiFi._https._tcp.local.", PORTA,
        addresses=[socket.inet_aton(ip)], server=HOST + "."), allow_name_change=True)
    return zc


def avisar_usb(ip):
    avisar("Cabo USB conectado.")
    print(f"\n{desenhar_qr(f'https://{ip}:{PORTA}')}\n  No celular, abra:                      https://{ip}:{PORTA}"
          f"\n  Primeira vez neste celular:            http://{ip}:{PORTA_INSTALAR}"
          "\n  Não abriu? No Windows: Configurações > Rede e Internet > Ethernet > Rede privada."
          f"\n  Código atual: {codigo['valor'][:4]} {codigo['valor'][4:]}\n", flush=True)


async def principal():
    PASTA.mkdir(parents=True, exist_ok=True)
    DADOS.mkdir(parents=True, exist_ok=True, mode=0o700)
    for resto in PASTA.glob(".enviando-*"):
        resto.unlink(missing_ok=True)
    ip, usb = enderecos()
    ca, chave_ca = carregar_ca()
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    emitir_certificado(tls, ca, chave_ca, [ip, *usb])
    fp = ca.fingerprint(hashes.SHA256()).hex(":").upper()

    app = web.Application(middlewares=[seguranca])
    hosts = app["hosts"] = {f"{i}:{PORTA}" for i in (HOST, ip, *usb)}
    app.add_routes([
        web.get("/app.webmanifest", manifesto), web.get("/sw.js", service_worker),
        web.get("/icones/{tam:192|512}.png", icone),
        web.get("/", pagina), web.post("/entrar/codigo", entrar_codigo),
        web.post("/entrar/bio-opcoes", bio_opcoes), web.post("/entrar/bio", bio_entrar),
        web.post("/cadastro/opcoes", cadastro_opcoes), web.post("/cadastro/salvar", cadastro_salvar),
        web.get("/aparelhos", listar_aparelhos), web.post("/aparelhos/remover", remover_aparelho),
        web.post("/sair", sair), web.get("/arquivos", listar), web.get("/baixar", baixar),
        web.post("/enviar", enviar), web.post("/apagar", apagar)])

    # Página sem senha: mostra só as instruções e o certificado público.
    async def instalar(req):
        aqui = req.url.host if f"{req.url.host}:{PORTA}" in hosts else ip
        return web.Response(content_type="text/html", text=trocar(
            INSTALAR, CSS=CSS, FP=fp, ORIGEM=ORIGEM, IP=aqui, PORTA=str(PORTA)))

    async def certificado(_):
        return web.Response(body=ca.public_bytes(serialization.Encoding.DER),
                            content_type="application/x-x509-ca-cert",
                            headers={"Content-Disposition": 'attachment; filename="pastawifi.crt"'})
    app2 = web.Application()
    app2.add_routes([web.get("/", instalar), web.get("/pastawifi.crt", certificado)])

    for a, porta, ctx in ((app, PORTA, tls), (app2, PORTA_INSTALAR, None)):
        runner = web.AppRunner(a, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", porta, ssl_context=ctx).start()

    zc = await anunciar(ip)
    link = f"http://{ip}:{PORTA_INSTALAR}"
    print(f"\n{desenhar_qr(link)}\n  PRIMEIRA VEZ (aponte a câmera):  {link}"
          f"\n  DEPOIS, use sempre:              {ORIGEM}\n  Pasta no PC:                     {PASTA}"
          f"\n  Impressão do certificado (SHA-256):\n  {fp}")
    novo_codigo()
    print("  Deixe esta janela aberta. Para parar: Ctrl+C.", flush=True)
    estado.update(ip=ip, usb=usb, fp=fp, aparelhos=ler_aparelhos(),
                  loop=asyncio.get_running_loop(), pronto=True)
    for i in usb:
        avisar_usb(i)
    try:
        while True:  # percebe cabo ligado ou desligado e troca de Wi-Fi
            await asyncio.sleep(3)
            try:
                novo_ip, novo_usb = enderecos()
            except OSError:  # a rede está mudando neste instante
                continue
            if (novo_ip, novo_usb) == (ip, usb):
                continue
            emitir_certificado(tls, ca, chave_ca, [novo_ip, *novo_usb])
            hosts.clear()
            hosts.update(f"{i}:{PORTA}" for i in (HOST, novo_ip, *novo_usb))
            for i in novo_usb:
                if i not in usb:
                    avisar_usb(i)
            if usb and not novo_usb:
                avisar("Cabo USB desconectado.")
            if novo_ip != ip:
                avisar(f"A rede mudou. Novo endereço: https://{novo_ip}:{PORTA}")
                await zc.async_close()
                zc = await anunciar(novo_ip)
            ip, usb = novo_ip, novo_usb
            estado.update(ip=ip, usb=usb)
    finally:
        await zc.async_close()


def no_terminal():
    try:
        asyncio.run(principal())
    except KeyboardInterrupt:
        print("\n  PastaWiFi parado.")
    except OSError as e:
        sys.exit(f"\n  Não foi possível iniciar: {e}\n  O PastaWiFi já está aberto em outra janela?")


if __name__ == "__main__":
    if os.environ.get("PASTAWIFI_REGISTRO"):  # usado nos testes: o .exe não tem terminal
        sys.stdout = sys.stderr = open(os.environ["PASTAWIFI_REGISTRO"], "a", encoding="utf-8")
    elif sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    if "--terminal" in sys.argv:
        no_terminal()
    else:
        try:
            import janela
            janela.abrir(sys.modules[__name__], "--minimizado" in sys.argv)
        except Exception as e:
            if type(e).__name__ not in ("ImportError", "ModuleNotFoundError", "TclError"):
                raise
            print(f"  Sem janela ({e}). Usando o terminal.")  # Linux sem tela
            no_terminal()
