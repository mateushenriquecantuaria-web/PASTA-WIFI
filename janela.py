"""Janela do PastaWiFi: conexão, arquivos, aparelhos e ajuda num lugar só."""
import asyncio, os, secrets, shutil, subprocess, threading, time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import qrcode

VERDE, FUNDO, CARTAO, TEXTO, SUAVE = "#0b6b50", "#f3f5f4", "#ffffff", "#16211d", "#5b6b65"
FONTE = "Segoe UI"


def tamanho(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return (f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}").replace(".", ",")
        n /= 1024


class Janela:
    def __init__(self, programa, minimizada=False):
        self.p, self.usb_antes, self.qr_atual, self.lista_atual = programa, [], None, None
        self.tarefa = self.erro = self.fechando = None
        if os.name == "nt":  # texto nítido e ícone próprio na barra de tarefas
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PastaWiFi")
        self.j = tk.Tk()
        self.e = max(1.0, self.j.winfo_fpixels("1i") / 96)  # escala da tela
        self.j.title("PastaWiFi")
        self.j.iconphoto(True, tk.PhotoImage(file=programa.ICONES / "192.png"))
        self.j.configure(bg=FUNDO)
        larg = min(int(800 * self.e), self.j.winfo_screenwidth() - 40)
        alt = min(int(600 * self.e), self.j.winfo_screenheight() - 100)
        self.j.geometry(f"{larg}x{alt}")
        self.j.minsize(min(larg, int(720 * self.e)), min(alt, int(540 * self.e)))
        self.j.protocol("WM_DELETE_WINDOW", self.fechar)
        self.estilos()
        self.montar()
        if minimizada:
            self.j.iconify()
        self.servidor = threading.Thread(target=self.rodar_servidor, daemon=True)
        self.servidor.start()
        self.j.after(200, self.atualizar)

    # ------------------------------------------------------------ servidor
    def rodar_servidor(self):
        async def rodar():
            self.tarefa = asyncio.current_task()
            await self.p.principal()
        try:
            asyncio.run(rodar())
        except asyncio.CancelledError:
            pass
        except OSError as e:
            self.erro = f"{e}\n\nO PastaWiFi já está aberto em outra janela?"
        except Exception as e:
            self.erro = repr(e)

    def no_servidor(self, funcao, *args):
        if self.p.estado["pronto"]:
            self.p.estado["loop"].call_soon_threadsafe(funcao, *args)

    # ------------------------------------------------------------ aparência
    def estilos(self):
        s = ttk.Style(self.j)
        s.theme_use("clam")
        s.configure(".", background=CARTAO, foreground=TEXTO, font=(FONTE, 10))
        s.configure("TNotebook", background=FUNDO, borderwidth=0)
        s.configure("TNotebook.Tab", padding=(16, 8), background=FUNDO, foreground=SUAVE,
                    font=(FONTE, 10, "bold"))
        s.map("TNotebook.Tab", background=[("selected", CARTAO)], foreground=[("selected", VERDE)],
              padding=[("selected", (16, 8))])
        s.configure("TButton", padding=(12, 7), background=CARTAO)
        s.configure("P.TButton", background=VERDE, foreground="#ffffff", font=(FONTE, 10, "bold"))
        s.map("P.TButton", background=[("active", "#095a43"), ("disabled", "#9bb8ae")])
        s.map("TRadiobutton", background=[("active", CARTAO)])
        s.configure("S.TLabel", foreground=SUAVE)
        s.configure("T.TLabel", font=(FONTE, 13, "bold"))
        s.configure("Treeview", rowheight=int(28 * self.e), fieldbackground=CARTAO)
        s.configure("Treeview.Heading", font=(FONTE, 10, "bold"), padding=6)
        s.map("Treeview", background=[("selected", VERDE)], foreground=[("selected", "#ffffff")])

    def montar(self):
        topo = tk.Frame(self.j, bg=VERDE)
        topo.pack(fill="x")
        tk.Label(topo, text="PastaWiFi", bg=VERDE, fg="#ffffff",
                 font=(FONTE, 17, "bold")).pack(side="left", padx=18, pady=12)
        self.situacao = tk.Label(topo, text="Iniciando...", bg=VERDE, fg="#ffffff", font=(FONTE, 10))
        self.situacao.pack(side="right", padx=18)
        self.evento = tk.Label(self.j, bg=FUNDO, fg=SUAVE, anchor="w", font=(FONTE, 9))
        self.evento.pack(side="bottom", fill="x", padx=16, pady=(0, 8))
        self.abas = ttk.Notebook(self.j)
        self.abas.pack(fill="both", expand=True, padx=14, pady=10)
        for nome, monta in (("Conectar", self.aba_conectar), ("Arquivos", self.aba_arquivos),
                            ("Aparelhos", self.aba_aparelhos), ("Ajuda", self.aba_ajuda)):
            quadro = ttk.Frame(self.abas, padding=18)
            self.abas.add(quadro, text=nome)
            monta(quadro)

    def aba_conectar(self, q):
        self.modo = tk.StringVar(value="primeira")
        linha = ttk.Frame(q)
        linha.pack(fill="x", pady=(0, 14))
        self.botoes = {}
        for valor, texto in (("primeira", "Primeira vez no celular"),
                             ("depois", "Celular já preparado"), ("usb", "Cabo USB")):
            self.botoes[valor] = ttk.Radiobutton(linha, text=texto, value=valor, variable=self.modo)
            self.botoes[valor].pack(side="left", padx=(0, 18))
        lado = int(270 * self.e)
        self.qr = tk.Canvas(q, width=lado, height=lado, bg="#ffffff", highlightthickness=0)
        self.qr.pack(side="left", anchor="n")
        d = ttk.Frame(q)
        d.pack(side="left", fill="both", expand=True, padx=(22, 0))
        ttk.Label(d, text="1. Aponte a câmera para o QR code", style="T.TLabel").pack(anchor="w")
        ttk.Label(d, text="Ou digite este endereço no Chrome:", style="S.TLabel").pack(anchor="w", pady=(4, 2))
        l = ttk.Frame(d)
        l.pack(fill="x")
        self.link = tk.StringVar()
        ttk.Entry(l, textvariable=self.link, state="readonly", font=(FONTE, 11)).pack(
            side="left", fill="x", expand=True, ipady=4)
        ttk.Button(l, text="Copiar", command=self.copiar).pack(side="left", padx=(8, 0))
        self.dica = ttk.Label(d, style="S.TLabel", justify="left", wraplength=int(380 * self.e))
        self.dica.pack(anchor="w", pady=(6, 18))
        ttk.Label(d, text="2. Digite este código no celular", style="T.TLabel").pack(anchor="w")
        self.codigo = ttk.Label(d, text="---- ----", foreground=VERDE, font=(FONTE, 32, "bold"))
        self.codigo.pack(anchor="w")
        ttk.Label(d, text="Serve para um aparelho só. Depois, um novo aparece aqui.",
                  style="S.TLabel").pack(anchor="w", pady=(0, 8))
        ttk.Button(d, text="Gerar outro código",
                   command=lambda: self.no_servidor(self.p.novo_codigo)).pack(anchor="w")

    def tabela(self, q, colunas):
        quadro = ttk.Frame(q)
        t = ttk.Treeview(quadro, columns=[c[0] for c in colunas], show="headings")
        for nome, largura, estica in colunas:
            t.heading(nome, text=nome, anchor="w")
            t.column(nome, width=int(largura * self.e), stretch=estica, anchor="w")
        barra = ttk.Scrollbar(quadro, command=t.yview)
        t.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        quadro.pack(fill="both", expand=True)
        return t

    def aba_arquivos(self, q):
        l = ttk.Frame(q)
        l.pack(fill="x", pady=(0, 12))
        self.b_add = ttk.Button(l, text="Adicionar arquivos", style="P.TButton", command=self.adicionar)
        self.b_add.pack(side="left")
        ttk.Button(l, text="Abrir pasta", command=self.abrir_pasta).pack(side="left", padx=8)
        ttk.Button(l, text="Mostrar selecionado", command=self.mostrar).pack(side="left")
        self.vazio = ttk.Label(q, style="S.TLabel", text="")
        self.vazio.pack(anchor="w", pady=(0, 6))
        self.arquivos = self.tabela(q, (("Nome", 380, True), ("Tamanho", 100, False), ("Data", 140, False)))
        self.arquivos.bind("<Double-1>", lambda e: self.mostrar())

    def aba_aparelhos(self, q):
        ttk.Label(q, style="S.TLabel", text="Aparelhos que entram com digital ou rosto. "
                  "Perdeu o celular? Remova-o aqui.").pack(anchor="w", pady=(0, 10))
        self.aparelhos = self.tabela(q, (("Aparelho", 380, True), ("Último acesso", 180, False)))
        ttk.Button(q, text="Remover selecionado", command=self.remover).pack(anchor="w", pady=(12, 0))

    def aba_ajuda(self, q):
        barra = ttk.Scrollbar(q)
        barra.pack(side="right", fill="y")
        self.ajuda = tk.Text(q, wrap="word", bg=CARTAO, fg=TEXTO, relief="flat", font=(FONTE, 10),
                             spacing3=5, highlightthickness=0, yscrollcommand=barra.set)
        self.ajuda.pack(fill="both", expand=True)
        barra.configure(command=self.ajuda.yview)
        self.ajuda.tag_configure("t", font=(FONTE, 12, "bold"), foreground=VERDE, spacing1=12)
        self.ajuda.configure(state="disabled")

    def preencher_ajuda(self):
        p = self.p
        partes = (
            ("Primeira vez no celular", "Na aba Conectar, leia o QR code de “Primeira vez”, baixe o certificado e "
             "instale. A página do celular mostra o caminho no Android e no iPhone. Isso libera a digital e o rosto.\n"
             "Depois, abra o PastaWiFi no celular, digite o código e toque em Ativar digital ou rosto."),
            ("Ícone no celular", "Android: toque em Instalar aplicativo, ou menu do Chrome > Adicionar à tela inicial.\n"
             "iPhone: Compartilhar > Adicionar à Tela de Início."),
            ("Cabo USB", "Android: Configurações > Conexões > Roteador Wi-Fi e ancoragem > Ancoragem USB.\n"
             "iPhone: Ajustes > Acesso Pessoal.\nO PastaWiFi percebe o cabo sozinho. Pelo cabo, a entrada é só com o "
             "código. Deixe o celular no Wi-Fi para o PC não gastar seus dados móveis."),
            ("O celular não abre a página?", "Confira se os dois estão no mesmo Wi-Fi.\nNo Windows, marque a rede como "
             "privada: Configurações > Rede e Internet > Wi-Fi (ou Ethernet, no cabo) > Rede privada.\n"
             "Se o Firewall perguntar, permita em redes privadas."),
            ("Onde ficam as coisas", f"Arquivos: {p.PASTA}\nChaves e aparelhos: {p.DADOS} (não apague nem compartilhe)\n"
             f"Apagados pelo celular: {p.PASTA / '.lixeira'}"),
            ("Conferir o certificado", "A impressão SHA-256 no celular deve ser igual a esta:\n" + p.estado["fp"]))
        self.ajuda.configure(state="normal")
        for titulo, texto in partes:
            self.ajuda.insert("end", titulo + "\n", "t", texto + "\n")
        self.ajuda.configure(state="disabled")

    # ------------------------------------------------------------ ações
    def copiar(self):
        self.j.clipboard_clear()
        self.j.clipboard_append(self.link.get())
        self.p.avisar("Endereço copiado.")

    def adicionar(self):
        nomes = filedialog.askopenfilenames(parent=self.j, title="Adicionar arquivos")
        if nomes:
            self.b_add.configure(state="disabled")
            threading.Thread(target=self.copiar_arquivos, args=(nomes,), daemon=True).start()

    def copiar_arquivos(self, nomes):
        for n in nomes:
            temp = self.p.PASTA / f".enviando-{secrets.token_hex(8)}"
            try:
                self.p.avisar(f"Adicionando: {os.path.basename(n)}")
                shutil.copy2(n, temp)
                os.rename(temp, self.p.sem_repetir(self.p.PASTA / self.p.nome_limpo(os.path.basename(n))))
                self.p.avisar(f"Adicionado: {os.path.basename(n)}")
            except OSError as e:
                self.p.avisar(f"Não foi possível adicionar {os.path.basename(n)}: {e.strerror}")
            finally:
                temp.unlink(missing_ok=True)
        self.copiou = True

    def abrir_pasta(self):
        if os.name == "nt":
            os.startfile(self.p.PASTA)
        else:
            subprocess.Popen(["xdg-open", str(self.p.PASTA)])

    def mostrar(self):
        """Mostra no Explorador, sem executar: o arquivo pode ter vindo de outro aparelho."""
        s = self.arquivos.selection()
        if s and os.name == "nt":
            subprocess.Popen(f'explorer /select,"{self.p.PASTA / self.arquivos.set(s[0], "Nome")}"')
        else:
            self.abrir_pasta()

    def remover(self):
        for i in self.aparelhos.selection():
            if messagebox.askyesno("PastaWiFi", "Remover este aparelho? Ele perde o acesso agora.", parent=self.j):
                self.no_servidor(self.p.tirar_aparelho, i)

    def fechar(self):
        if self.erro or messagebox.askokcancel(
                "PastaWiFi", "Fechar o PastaWiFi? O celular fica sem acesso até você abrir de novo.\n\n"
                "Para deixar funcionando, só minimize.", parent=self.j):
            self.fechando = True
            if self.tarefa and self.p.estado["loop"]:
                self.p.estado["loop"].call_soon_threadsafe(self.tarefa.cancel)
            self.servidor.join(4)
            self.j.destroy()

    # ------------------------------------------------------------ atualização
    def desenhar_qr(self, link):
        if link == self.qr_atual:
            return
        self.qr_atual = link
        qr = qrcode.QRCode(border=2)
        qr.add_data(link)
        m = qr.get_matrix()
        lado, c = int(self.qr["width"]), int(self.qr["width"]) // len(m)
        folga = (lado - c * len(m)) // 2
        self.qr.delete("all")
        for y, linha in enumerate(m):
            for x, cheio in enumerate(linha):
                if cheio:
                    self.qr.create_rectangle(folga + x * c, folga + y * c, folga + (x + 1) * c,
                                             folga + (y + 1) * c, fill="#000000", width=0)

    def atualizar(self):
        if self.erro:
            messagebox.showerror("PastaWiFi", "Não foi possível iniciar.\n\n" + self.erro, parent=self.j)
            self.j.destroy()
            return
        e = self.p.estado
        if e["pronto"]:
            if not self.ajuda.get("1.0", "2.0").strip():
                self.preencher_ajuda()
            self.atualizar_conexao(e)
            self.atualizar_arquivos()
            self.atualizar_aparelhos(e)
        if e["eventos"]:
            self.evento.configure(text=e["eventos"][-1])
        self.j.after(1000, self.atualizar)

    def atualizar_conexao(self, e):
        usb = list(e["usb"])
        if usb and not self.usb_antes:
            self.modo.set("usb")
        elif not usb and self.modo.get() == "usb":
            self.modo.set("depois")
        self.usb_antes = usb
        self.botoes["usb"].configure(state="normal" if usb else "disabled",
                                     text="Cabo USB" if usb else "Cabo USB (não conectado)")
        sem_rede = e["ip"] == "127.0.0.1" and not usb
        self.situacao.configure(text="Sem rede. Conecte o PC ao Wi-Fi." if sem_rede else
                                "Funcionando pelo cabo e pela rede" if usb else "Funcionando")
        modo, p = self.modo.get(), self.p
        link, dica = {
            "primeira": (f"http://{e['ip']}:{p.PORTA_INSTALAR}",
                         "O celular precisa estar no mesmo Wi-Fi. A página ensina a instalar o certificado."),
            "depois": (p.ORIGEM, f"Não abriu? Use https://{e['ip']}:{p.PORTA} e entre com o código."),
            "usb": (f"https://{usb[0]}:{p.PORTA}" if usb else "",
                    f"Primeira vez neste celular? Abra antes http://{usb[0]}:{p.PORTA_INSTALAR}" if usb else ""),
        }[modo]
        self.link.set(link)
        self.dica.configure(text=dica)
        self.desenhar_qr(link)
        c = p.codigo["valor"]
        self.codigo.configure(text=f"{c[:4]} {c[4:]}")

    def atualizar_arquivos(self):
        if getattr(self, "copiou", False):
            self.copiou = False
            self.b_add.configure(state="normal")
        itens = []
        try:
            for f in os.scandir(self.p.PASTA):
                if not f.name.startswith("."):
                    s = f.stat()
                    itens.append((s.st_mtime, f.name, "Pasta" if f.is_dir() else tamanho(s.st_size)))
        except OSError:
            return
        itens.sort(reverse=True)
        if itens == self.lista_atual:
            return
        self.lista_atual = itens
        marcado = {self.arquivos.set(i, "Nome") for i in self.arquivos.selection()}
        self.arquivos.delete(*self.arquivos.get_children())
        for data, nome, tam in itens:
            i = self.arquivos.insert("", "end", values=(
                nome, tam, time.strftime("%d/%m/%Y %H:%M", time.localtime(data))))
            if nome in marcado:
                self.arquivos.selection_add(i)
        self.vazio.configure(text=f"{len(itens)} na pasta {self.p.PASTA}" if itens else
                             "Nada aqui ainda. Adicione arquivos ou envie pelo celular.")

    def atualizar_aparelhos(self, e):
        novo = {i: (a["nome"], a["ultimo"]) for i, a in e["aparelhos"].items()}
        atual = {i: tuple(self.aparelhos.item(i, "values")) for i in self.aparelhos.get_children()}
        if novo != atual:
            self.aparelhos.delete(*atual)
            for i, v in novo.items():
                self.aparelhos.insert("", "end", iid=i, values=v)


def abrir(programa, minimizada=False):
    Janela(programa, minimizada).j.mainloop()
