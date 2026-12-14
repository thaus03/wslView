![wslView](assets/icon.png)

# wslView

Aplicativo desktop leve em Python para gerenciar distribuições WSL no Windows.

**Versão estável:** [v0.3.0 para Windows x64](https://github.com/thaus03/wslView/releases/tag/v0.3.0) ·
[Changelog](CHANGELOG.md) · [Wiki](https://github.com/thaus03/wslView/wiki)

## Usar o pacote Windows

O pacote requer Windows x64 e WSL instalado. O Python e as demais dependências
já estão incluídos.

1. Baixe o [ZIP da v0.3.0](https://github.com/thaus03/wslView/releases/download/v0.3.0/wslView-windows-x64.zip).
2. Antes de extrair, [verifique o SHA-256 conforme o guia de instalação](https://github.com/thaus03/wslView/wiki/Instalacao).
3. Extraia o ZIP inteiro, mantenha a pasta `_internal` ao lado do executável
   e abra `wslView\wslView.exe`.

## Rodar a partir do código-fonte

- Windows 10/11 com WSL instalado
- Python 3.11+
- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) para a interface

```bash
git clone https://github.com/thaus03/wslView.git
cd wslView
pip install -r requirements.txt
python main.py
```

## Funcionalidades e menus

- **Tabela:** mostra as distros instaladas, estado, versão do WSL (1 ou 2),
  S.O. e tamanho lógico do VHDX (WSL2). Permite navegar com Tab e setas.
- **Distribuição:** atualizar a lista, iniciar ou parar a distro selecionada
  e encerrar todas. As operações do WSL rodam em segundo plano.
- **Ajuda:** tamanho do VHDX, verificação e instalação de atualizações do WSL,
  cópia de diagnóstico e informações sobre o wslView.

Na Wiki: [uso e menus](https://github.com/thaus03/wslView/wiki/Uso-e-menus),
[diagnóstico](https://github.com/thaus03/wslView/wiki/Diagnostico) e
[compilação e publicação](https://github.com/thaus03/wslView/wiki/Gerando-o-executavel).

## Licença

O wslView é distribuído sob a [Licença MIT](LICENSE).
