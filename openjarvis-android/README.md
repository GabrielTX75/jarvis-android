# OpenJarvis Android — adaptação independente

Aplicativo Android experimental, separado do projeto JARVIS anterior. Este repositório contém uma adaptação comunitária para Android; não é um APK oficial nem executa todo o backend Python/Rust do OpenJarvis original.

## Estado desta versão
- Aplicativo Android nativo (Kotlin).
- Conversa por API com Groq ou Google Gemini.
- Chaves configuradas pelo usuário e armazenadas em preferências criptografadas do Android.
- Memória local de conversa no dispositivo.
- Sem EXE e sem servidor próprio.
- Requer internet e uma chave de API válida para respostas de IA.

## Limitações
Esta primeira versão não inclui todos os agentes, ferramentas, benchmarks, integração de desktop ou runtime local do projeto OpenJarvis. Não há execução offline de um modelo grande. A compatibilidade e o consumo no Galaxy A06 precisam ser testados no aparelho.

## Build
O workflow GitHub Actions em `.github/workflows/build-apk.yml` gera um APK de depuração. O APK só deve ser considerado pronto após a compilação terminar com sucesso e o artefato ser verificado.

## Créditos e licença
OpenJarvis é um projeto independente do grupo open-jarvis. Esta adaptação não é endossada por seus autores. Consulte a licença Apache-2.0 e mantenha os avisos de atribuição ao redistribuir componentes derivados.
Projeto original: https://github.com/open-jarvis/OpenJarvis
