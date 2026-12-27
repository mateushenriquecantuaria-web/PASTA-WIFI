; Gera o PastaWiFi-Instalador.exe (Inno Setup 6). Instala só para o usuário atual, sem pedir senha.
#ifndef Versao
  #define Versao "1.0.0"
#endif
[Setup]
AppId={{7B0E5E0C-3C1B-4B57-9C55-0B6B50A57A1F}
AppName=PastaWiFi
AppVersion={#Versao}
DefaultDirName={autopf}\PastaWiFi
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=PastaWiFi-Instalador
SetupIconFile=icones\app.ico
UninstallDisplayIcon={app}\PastaWiFi.exe
CloseApplications=yes
WizardStyle=modern
[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Tasks]
Name: "area"; Description: "Criar ícone na Área de Trabalho"
Name: "inicio"; Description: "Abrir junto com o Windows (minimizado)"; Flags: unchecked
[Files]
Source: "dist\PastaWiFi.exe"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{autoprograms}\PastaWiFi"; Filename: "{app}\PastaWiFi.exe"
Name: "{autodesktop}\PastaWiFi"; Filename: "{app}\PastaWiFi.exe"; Tasks: area
Name: "{userstartup}\PastaWiFi"; Filename: "{app}\PastaWiFi.exe"; Parameters: "--minimizado"; Tasks: inicio
[Run]
Filename: "{app}\PastaWiFi.exe"; Description: "Abrir o PastaWiFi agora"; Flags: nowait postinstall skipifsilent
