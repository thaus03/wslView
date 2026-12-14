![wslView](assets/icon.png)

# wslView

Aplicativo desktop leve em Python para gerenciar distribuições WSL no Windows.

## Requisitos

- Windows 10/11 com WSL instalado
- Python 3.11+
- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) para a
  interface (única dependência externa do projeto — desvio deliberado da
  ideia original de usar só a stdlib, em troca de um visual mais moderno)

## Instalação e execução

```bash
git clone https://github.com/thaus03/wslView.git
cd wslView
pip install -r requirements.txt
python main.py
```

## Funcionalidades

- Listar todas as distros WSL instaladas com status (Running/Stopped)
- Iniciar uma distro selecionada
- Parar uma distro selecionada
- Encerrar todas as distros de uma vez ("Shutdown All")
- Exibir o tamanho lógico do arquivo VHDX no Windows (WSL2), em unidades binárias
  (KiB, MiB, GiB, TiB). Não representa o uso dentro do Linux nem o espaço
  fisicamente ocupado no disco do Windows. Veja **Ajuda → Tamanho do VHDX**.
- Atualização de status via botão "Refresh" (sem polling automático)

O nome do S.O. só é consultado para distribuições em execução na listagem
mais recente. Um nome encontrado é reutilizado enquanto a distribuição
continuar aparecendo em execução com a mesma versão do WSL. A consulta é
refeita se essa condição mudar, se a listagem falhar ou após uma ação bem-sucedida
de iniciar ou parar a distribuição (ou de encerrar todas) no wslView.
Não há consultas em segundo plano entre atualizações.

Em **Ajuda → Verificar atualizações do WSL**, o aplicativo consulta a versão
estável publicada pela Microsoft no GitHub. Se houver uma versão mais recente,
você pode confirmar a instalação pelo comando oficial `wsl --update`.
O Windows pode solicitar permissão de administrador. Versões antigas do WSL
integradas ao Windows podem não oferecer `wsl --version`; nesse caso,
consulte o Windows Update.

Após uma falha, **Ajuda → Copiar diagnóstico** copia os detalhes do último erro
para a área de transferência. Os detalhes podem incluir caminhos ou nomes;
revise o texto antes de compartilhar. O aplicativo não grava nem envia o diagnóstico.

## Gerando o executável (.exe)

Um `.exe` pronto é gerado automaticamente a cada push/PR pela CI — veja o
artifact `wslView-windows` na aba [Actions](https://github.com/thaus03/wslView/actions).
Para compilar localmente, o passo a passo está na
[Wiki](https://github.com/thaus03/wslView/wiki/Gerando-o-executavel).

## Changelog

Veja as [Releases do GitHub](https://github.com/thaus03/wslView/releases) para o changelog detalhado de cada versão.

## Verificações locais

Com `ruff`, `mypy` e as dependências do projeto instalados:

```bash
python -m unittest discover -s tests -v
ruff check .
mypy --platform win32 main.py gui.py controller.py theme.py wsl_manager.py
```
