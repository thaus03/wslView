![wslView](assets/icon.png)

# wslView

Aplicativo desktop leve em Python para gerenciar distribuições WSL no Windows.

**Versão estável:** [v0.3.0 para Windows x64](https://github.com/thaus03/wslView/releases/tag/v0.3.0) ·
[Changelog](CHANGELOG.md) · [Wiki](https://github.com/thaus03/wslView/wiki)

## Usar o pacote Windows

1. Baixe o [ZIP](https://github.com/thaus03/wslView/releases/download/v0.3.0/wslView-windows-x64.zip)
   e o [arquivo SHA-256](https://github.com/thaus03/wslView/releases/download/v0.3.0/wslView-windows-x64.zip.sha256)
   da versão v0.3.0.
2. Antes de extrair, no PowerShell, dentro da pasta onde salvou os dois arquivos, confira o SHA-256:

   ```powershell
   $expected = ((Get-Content .\wslView-windows-x64.zip.sha256 -Raw).Trim() -split '\s+')[0]
   $actual = (Get-FileHash .\wslView-windows-x64.zip -Algorithm SHA256).Hash
   if ($actual -ne $expected) { throw 'SHA-256 não confere; descarte o ZIP.' }
   'SHA-256 confere.'
   ```

3. Extraia o ZIP inteiro e abra `wslView\wslView.exe`. Não mova apenas o
   executável: a pasta `_internal` contém as bibliotecas e os recursos.

O pacote requer Windows x64 e WSL instalado, mas inclui Python e as demais
dependências. O checksum verifica se o ZIP corresponde ao publicado naquela
Release; não é uma assinatura digital.

## Rodar a partir do código-fonte

- Windows 10/11 com WSL instalado
- Python 3.11+
- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) para a
  interface (única dependência externa do projeto — desvio deliberado da
  ideia original de usar só a stdlib, em troca de um visual mais moderno)

```bash
git clone https://github.com/thaus03/wslView.git
cd wslView
pip install -r requirements.txt
python main.py
```

## Funcionalidades e menus

O wslView lista as distros instaladas, o estado, a versão do WSL (1 ou 2),
o S.O. e o tamanho lógico do VHDX. Use **Tab** para navegar entre os controles
e as setas para selecionar uma distro na tabela.

- **Distribuição → Atualizar:** consulta a lista sem travar a interface. Não há
  atualização periódica; se a consulta falhar, a última lista permanece visível
  com aviso de dados desatualizados.
- **Distribuição → Iniciar:** disponível para uma distro parada. O comando
  `true` termina imediatamente; o aplicativo não mantém processos para
  impedir que a distro pare.
- **Distribuição → Parar:** disponível para uma distro em execução; pede
  confirmação antes de encerrar seus processos.
- **Distribuição → Encerrar todas…:** pede confirmação antes de encerrar
  todas as distros em execução.
- **Ajuda → Tamanho do VHDX:** explica o tamanho lógico do arquivo no Windows
  (WSL2), em KiB, MiB, GiB e TiB. Ele não mede o uso dentro do Linux nem o
  espaço fisicamente ocupado no disco do Windows.
- **Ajuda → Sobre o wslView:** mostra a versão do aplicativo e as versões
  de Python, Tk e CustomTkinter em uso.

O nome na coluna **S.O.** vem de `/etc/os-release` e só é consultado para
distribuições em execução na listagem mais recente. Um nome encontrado é reutilizado enquanto a distribuição
continuar aparecendo em execução com a mesma versão do WSL. A consulta é
refeita se essa condição mudar, se a listagem falhar ou após uma ação bem-sucedida
de iniciar ou parar a distribuição (ou de encerrar todas) no wslView.
Em outras distribuições, ou se o nome estiver indisponível, a coluna mostra
um travessão. Não há consultas em segundo plano entre atualizações.

Em **Ajuda → Verificar atualizações do WSL**, o aplicativo consulta a versão
estável publicada pela Microsoft no GitHub. Se houver uma versão mais recente,
você pode confirmar a instalação pelo comando oficial `wsl --update`.
O Windows pode solicitar permissão de administrador. Versões antigas do WSL
integradas ao Windows podem não oferecer `wsl --version`; nesse caso,
consulte o Windows Update.

Após uma falha, **Ajuda → Copiar diagnóstico** copia os detalhes do último erro
para a área de transferência. Os detalhes podem incluir caminhos ou nomes;
revise o texto antes de compartilhar. O aplicativo não grava nem envia o diagnóstico.

Veja a [Wiki](https://github.com/thaus03/wslView/wiki) para instruções de uso,
diagnóstico e compilação.

## Gerando o executável (.exe)

Para compilar localmente no Windows x64, use a versão de Python indicada em
[`.github/windows-python-version`](.github/windows-python-version), em um
ambiente virtual novo, e execute:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
.\scripts\build-windows.ps1
```

O script usado também pela CI instala as versões fixadas em
[`requirements-build-windows.txt`](requirements-build-windows.txt), empacota o
aplicativo, extrai o ZIP e testa a abertura do executável de outro diretório.
O teste encerra a janela sem consultar ou alterar distros e tem limite de 30 segundos.
Na CI, ele roda no runner Windows x64 (`windows-latest`); não substitui um
teste com WSL real. O ZIP e o checksum ficam em `dist\` e no artefato
`wslView-windows` na aba [Actions](https://github.com/thaus03/wslView/actions).

Para atualizar o ambiente de build, revise a versão do Python e os pinos
diretos e transitivos em conjunto. Rode o script em um ambiente virtual novo,
confirme o smoke e confira o pacote e seu checksum antes de publicar. Tags no
formato `vMAJOR.MINOR.PATCH` publicam uma Release após teste e build bem-sucedidos.
Os pacotes ainda não são assinados; veja a [avaliação de assinatura](docs/assinatura-windows.md).

## Changelog

Veja o [changelog](CHANGELOG.md) para o histórico de mudanças e as
[Releases do GitHub](https://github.com/thaus03/wslView/releases) para os downloads.

## Verificações locais

Com `ruff`, `mypy` e as dependências do projeto instalados:

```bash
python -m unittest discover -s tests -v
ruff check .
mypy --platform win32 main.py gui.py controller.py theme.py wsl_manager.py
```

## Licença

O wslView é distribuído sob a [Licença MIT](LICENSE).
