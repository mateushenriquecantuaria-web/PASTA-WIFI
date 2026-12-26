# PASTA-WIFI

Cria uma pasta no PC e compartilha pelo Wi-Fi. Qualquer aparelho na mesma rede
envia e baixa arquivos pelo Chrome, entrando com digital, rosto ou um código.

## Como usar (Windows)

1. Instale o [Python](https://www.python.org/downloads/).
2. Baixe este repositório (**Code → Download ZIP**), extraia e abra o `iniciar.bat`.
3. Se o Firewall do Windows perguntar, permita só em **redes privadas**.
4. No celular, aponte a câmera para o QR code e instale o certificado (só na primeira vez).
5. Abra `https://pastawifi.local:8443` e digite o código que aparece no PC.
6. Toque em **Ativar digital ou rosto**. Nas próximas vezes, entre sem código.
7. Toque em **Instalar aplicativo** para ter o ícone junto dos seus apps. Se o botão não
   aparecer: menu ⋮ do Chrome → **Adicionar à tela inicial** → **Instalar**. No iPhone:
   **Compartilhar → Adicionar à Tela de Início**.

No PC, os arquivos ficam na pasta `PastaWiFi`, dentro da pasta do usuário.

## Linux e Mac

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python pastawifi.py
```

## Segurança

- A digital e o rosto ficam no aparelho; o PC guarda só uma chave pública (WebAuthn).
- O código serve uma vez só; 5 erros bloqueiam novas tentativas por 1 minuto.
- A conexão usa HTTPS. O certificado só vale para `pastawifi.local` e redes locais.
- Aparelhos perdidos podem ser removidos pela página.
- Arquivos apagados pela página vão para `.lixeira`, dentro da pasta compartilhada.

As chaves ficam em `.pastawifi`, na pasta do usuário. Não compartilhe essa pasta.

## Limites

- Só funciona no mesmo Wi-Fi, com o PC ligado e o programa aberto.
- Muitos celulares Android só aceitam a digital, não o rosto.
- Em Android anterior ao 12, `pastawifi.local` pode não abrir: use o endereço com IP
  mostrado na página de instalação. Nele, a entrada é só com o código.
