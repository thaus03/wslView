# Assinatura de código no Windows

**Decisão atual: manter a distribuição sem assinatura até o mantenedor escolher
um provedor e aprovar os custos e a política de acesso.** Acompanhe a decisão
na [issue #33](https://github.com/thaus03/wslView/issues/33). O SHA-256 confere o
ZIP publicado, mas não autentica o desenvolvedor como faria uma assinatura
Authenticode.

## Opções e custos

| Opção | Custódia e acesso | Custos e requisitos |
| --- | --- | --- |
| [Azure Artifact Signing](https://learn.microsoft.com/azure/artifact-signing/) | Chave gerenciada pelo serviço; usar federação OIDC do GitHub Actions para acesso apenas por um ambiente protegido de release. | Assinatura mensal por plano, com cotas e possível cobrança por excedente. Requer elegibilidade regional e validação de identidade. Consulte o [preço vigente](https://azure.microsoft.com/pricing/details/artifact-signing/). |
| Certificado Authenticode de uma autoridade certificadora | Preferir chave não exportável em HSM compatível ou serviço de assinatura do fornecedor, com acesso de release restrito. Não versionar certificados privados nem guardar um PFX exportável na automação. | Cotar certificado, validação de identidade, renovação e equipamento ou serviço de custódia. Certificado autoassinado não é confiável por padrão nas máquinas dos usuários. |

## Se for adotada

- Assinar `wslView.exe` do pacote oficial de Release com SHA-256 e timestamp
  RFC 3161, depois do PyInstaller e antes do ZIP e do checksum. Não assinar
  artefatos de PR nem re-assinar bibliotecas de terceiros.
- Restringir o job a tags de release, com aprovação em ambiente protegido,
  privilégio mínimo e autenticação de curta duração. Não fornecer acesso de
  assinatura a código de PR.
- Verificar a assinatura, a cadeia e o timestamp com
  [SignTool](https://learn.microsoft.com/windows/win32/seccrypto/signtool)
  (`signtool verify /pa /v /tw wslView.exe`); tratar avisos como falha.
  Validar um artefato de teste em Windows antes de habilitar publicação assinada.
