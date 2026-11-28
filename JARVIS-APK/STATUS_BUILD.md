# Build do APK Android

Este diretório acompanha a entrega Android em primeiro lugar.

- Saída CI: APK de depuração para instalação e validação inicial.
- Compatibilidade declarada: Android 8.0 (API 26) ou superior.
- Dispositivo-alvo de validação: Samsung Galaxy A06.
- Estado do código: auditoria, testes unitários e compilação confirmados no CI do commit `d2b4b2ac98bca313c5164e8100c12f307931cf89`.
- Estado no aparelho: instalação, voz, memória migrada e comportamento em segundo plano ainda precisam de validação física.

## Última verificação CI — 28/11/2026

- Branch: `jarvis/blueprint-apk-exe-shared`.
- Auditoria estática da WebView e do transporte de IA: SUCESSO.
- Sintaxe do JavaScript local: SUCESSO.
- `:app:testDebugUnitTest`: SUCESSO.
- `:app:assembleDebug`: SUCESSO.
- Upload do artefato `JARVIS-APK`: SUCESSO.
- Execução: https://github.com/GabrielTX75/jarvis-android/actions/runs/46197725471
- Artefato: `app-debug.apk`, 74.489.976 bytes (aprox. 74,5 MB).
- ZIP do artefato: 49.412.020 bytes.
- SHA-256 do APK: `fbef23bd51ff74cb085ad7a8892239bfef55ebcb7f702e0450302bddfaef8864`.
- Expiração do artefato CI: 29/11/2026 às 22:40:36 UTC (19:40:36 em Recife).
- Tipo: APK de depuração, não uma versão de produção assinada. Se uma instalação anterior for recusada por incompatibilidade de assinatura, não desinstalar antes de exportar os dados locais.

## Histórico — 25/11/2026

- O commit `0b54fdbe` passou auditoria, testes e `assembleDebug`.
- O upload daquele artefato falhou por cota de armazenamento do GitHub Actions; o APK foi compilado, mas não ficou disponível naquela execução.
- Execução anterior: https://github.com/GabrielTX75/jarvis-android/actions/runs/45713933161.
