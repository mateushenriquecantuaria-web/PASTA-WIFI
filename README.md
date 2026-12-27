# PASTA-WIFI

Cria uma pasta no PC e compartilha pelo Wi-Fi. Qualquer aparelho na mesma rede
envia e baixa arquivos pelo Chrome, entrando com digital, rosto ou um código.

## Como usar (Windows)

1. Baixe o [instalador](https://github.com/mateushenriquecantuaria-web/PASTA-WIFI/releases/latest/download/PastaWiFi-Instalador.exe) (ou o [portátil](https://github.com/mateushenriquecantuaria-web/PASTA-WIFI/releases/latest/download/PastaWiFi.exe)).
2. Abra o arquivo. Se o Windows avisar que não conhece o programa: **Mais informações → Executar assim mesmo**.
3. Se o Firewall do Windows perguntar, permita só em **redes privadas**.
4. No celular, aponte a câmera para o QR code e instale o certificado (só na primeira vez).
5. Abra `https://pastawifi.local:8443` e digite o código que aparece no PC.
6. Toque em **Ativar digital ou rosto**. Nas próximas vezes, entre sem código.
7. Toque em **Instalar aplicativo** para ter o ícone junto dos seus apps. Se o botão não
   aparecer: menu ⋮ do Chrome → **Adicionar à tela inicial** → **Instalar**. No iPhone:
   **Compartilhar → Adicionar à Tela de Início**.

A janela do programa mostra tudo: QR code, código, arquivos, aparelhos e ajuda.
Para deixar funcionando, só minimize; fechar a janela encerra o acesso.

No PC, os arquivos ficam na pasta `PastaWiFi`, dentro da pasta do usuário.

## Pelo cabo USB

1. Ligue o celular ao PC com um cabo que transmita dados.
2. No Android: **Configurações → Conexões → Roteador Wi-Fi e ancoragem → Ancoragem USB**.
   No iPhone: **Ajustes → Acesso Pessoal** (o PC precisa do app Dispositivos Apple ou do iTunes).
3. O PastaWiFi percebe o cabo e mostra um endereço e um QR code. Abra no celular e digite o código.

Se não abrir, marque a rede do cabo como privada no Windows:
**Configurações → Rede e Internet → Ethernet → Rede privada**.

A ancoragem também divide a internet do celular com o PC. Se o celular não estiver no Wi-Fi,
o PC pode gastar os dados móveis.

## Gerar o .exe

O GitHub gera e testa o `PastaWiFi.exe` a cada mudança: aba **Actions → Gerar EXE →** execução
mais recente **→ Artifacts**. O `.exe` não precisa do Python instalado.

Para publicar uma versão nova: **Releases → Draft a new release**, crie uma tag como `v1.0.1` e
clique em **Publish release**. O `.exe` entra na Release em alguns minutos, se o teste passar.

Prefere rodar sem o `.exe`? Instale o [Python](https://www.python.org/downloads/), baixe este
repositório (**Code → Download ZIP**), extraia e abra o `iniciar.bat`.

## Linux e Mac

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python pastawifi.py             # janela (precisa do tkinter)
venv/bin/python pastawifi.py --terminal  # sem janela
```

## Segurança

- A digital e o rosto ficam no aparelho; o PC guarda só uma chave pública (WebAuthn).
- O código serve uma vez só; 5 erros bloqueiam novas tentativas por 1 minuto.
- A conexão usa HTTPS. O certificado só vale para `pastawifi.local` e redes locais.
- Aparelhos perdidos podem ser removidos pela página.
- Arquivos apagados pela página vão para `.lixeira`, dentro da pasta compartilhada.

As chaves ficam em `.pastawifi`, na pasta do usuário. Não compartilhe essa pasta.

## Limites

- Só funciona no mesmo Wi-Fi ou pelo cabo USB, com o PC ligado e o programa aberto.
- Pelo cabo USB, a entrada é só com o código.
- Muitos celulares Android só aceitam a digital, não o rosto.
- Em Android anterior ao 12, `pastawifi.local` pode não abrir: use o endereço com IP
  mostrado na página de instalação. Nele, a entrada é só com o código.
