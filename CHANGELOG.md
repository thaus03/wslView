# Changelog

## 0.3.0

### Interface e desempenho

- Adiciona o ícone do aplicativo, um menu nativo e a coluna de tamanho lógico do VHDX no Windows, com unidades binárias. ([#3], [#4], [#9], [#50])
- Melhora a navegação por teclado, padroniza os rótulos em pt-BR e habilita as ações conforme o estado da distro. Parar uma distro pede confirmação. ([#49])
- Move operações do WSL para segundo plano e preserva a lista e a seleção se a atualização falhar. A tabela só altera as linhas necessárias, o registro é lido uma vez por atualização e nomes de S.O. podem ser reaproveitados. ([#46], [#47], [#50])
- Mantém o rodapé visível no tamanho mínimo da janela. ([#60])

### WSL e diagnóstico

- Em **Ajuda**, é possível verificar se há uma versão estável mais recente do WSL, confirmar a instalação e consultar a versão do wslView no diálogo **Sobre**. ([#52])
- Melhora as mensagens de erro e permite copiar o diagnóstico em **Ajuda**. Localiza `wsl.exe` pelo diretório do sistema, sem depender do `PATH`. ([#7], [#46], [#54])
- Valida a saída da listagem, distingue uma lista vazia de uma falha e limita as ações quando o estado da distro é desconhecido. Melhora a decodificação da saída e usa o VHDX registrado pela distro. ([#8], [#47], [#55])

### Distribuição e manutenção

- Distribui o pacote completo para Windows x64 em ZIP, acompanhado de checksum SHA-256 e com a licença MIT incluída. A CI usa versões fixadas para empacotar e verifica se o executável abre e fecha sem consultar o WSL. ([#57], [#58])
- Atualiza a documentação e amplia os testes. Separa o controlador da interface e documenta as verificações com Ruff e mypy. ([#5], [#6], [#55], [#57])

## [0.2.0](https://github.com/thaus03/wslView/releases/tag/v0.2.0)

- Migra a interface para CustomTkinter, com tema claro/escuro e colunas que se ajustam ao tamanho da janela.
- Mostra o nome do S.O. das distros em execução e pede confirmação antes de encerrar todas.
- Configura a CI para gerar o executável Windows com as dependências em uma pasta (`--onedir`).

## [0.1.0](https://github.com/thaus03/wslView/releases/tag/v0.1.0)

- Primeira versão em Python/Tkinter: lista distribuições e seus estados, permite iniciar ou parar a selecionada, encerrar todas e atualizar a lista manualmente.

[#3]: https://github.com/thaus03/wslView/pull/3
[#4]: https://github.com/thaus03/wslView/pull/4
[#5]: https://github.com/thaus03/wslView/pull/5
[#6]: https://github.com/thaus03/wslView/pull/6
[#7]: https://github.com/thaus03/wslView/pull/7
[#8]: https://github.com/thaus03/wslView/pull/8
[#9]: https://github.com/thaus03/wslView/pull/9
[#46]: https://github.com/thaus03/wslView/pull/46
[#47]: https://github.com/thaus03/wslView/pull/47
[#49]: https://github.com/thaus03/wslView/pull/49
[#50]: https://github.com/thaus03/wslView/pull/50
[#52]: https://github.com/thaus03/wslView/pull/52
[#54]: https://github.com/thaus03/wslView/pull/54
[#55]: https://github.com/thaus03/wslView/pull/55
[#57]: https://github.com/thaus03/wslView/pull/57
[#58]: https://github.com/thaus03/wslView/pull/58
[#60]: https://github.com/thaus03/wslView/pull/60
