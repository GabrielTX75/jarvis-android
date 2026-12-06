# JARVIS Android — cliente OpenJarvis

Este repositório passa a priorizar **somente o APK Android**. O aplicativo é o cliente móvel; o processamento principal de IA é feito por um servidor OpenJarvis online.

## Arquitetura

- **Android:** Kotlin + WebView segura, interface escura com núcleo de partículas, voz pt-BR, síntese de voz, histórico e memória local.
- **Cérebro:** OpenJarvis executado em um servidor remoto com um mecanismo de inferência configurado.
- **Protocolo:** endpoint compatível com OpenAI Chat Completions: `/v1/chat/completions`.
- **Segredos:** token opcional do servidor guardado no armazenamento criptografado do Android. Não coloque chaves privadas no código ou no repositório.
- **Privacidade:** as mensagens enviadas ao servidor são processadas pelo serviço remoto. Não use informações sensíveis sem compreender a política do servidor.

## Configuração no APK

Em Menu → Inteligência artificial e APIs:

1. Informe a URL HTTPS completa do endpoint, por exemplo `https://seu-dominio.example/v1/chat/completions`.
2. Informe o identificador do modelo que está ativo no servidor OpenJarvis.
3. Informe o token Bearer somente se o servidor exigir.
4. Salve e teste a conexão. O Android solicita confirmação explícita quando um novo servidor remoto é configurado.

O endpoint e o modelo não são preenchidos com valores fictícios. O APK não funciona como assistente de IA até que exista um servidor real configurado.

## Servidor OpenJarvis

O servidor deve ser instalado em uma máquina ou serviço de hospedagem com recursos adequados para o modelo escolhido. O telefone não executa o modelo principal.

A documentação oficial do OpenJarvis descreve a instalação, a configuração de um mecanismo de inferência e o servidor compatível:

- https://github.com/open-jarvis/OpenJarvis
- https://open-jarvis.github.io/OpenJarvis/
- Início rápido: https://open-jarvis.github.io/OpenJarvis/getting-started/quickstart/

O comando de início documentado é `jarvis serve --port 8000`. Para acesso pelo APK fora da rede local, publique o serviço por HTTPS atrás de um proxy reverso e configure autenticação, limites de requisição e firewall. Não exponha diretamente uma porta de desenvolvimento à internet.

**Ainda não há servidor hospedado neste repositório.** A criação do backend não cria automaticamente uma conta de hospedagem nem fornece domínio, modelo ou credenciais.

## Compilar o APK

O workflow de GitHub Actions compila o APK Debug e publica o artefato para download em cada execução. O APK Debug é para testes; uma versão de distribuição precisa de assinatura de release própria.

Também é possível compilar localmente com JDK 17, Android SDK 35 e Gradle 8.9:

```bash
gradle assembleDebug
```

Saída: `app/build/outputs/apk/debug/app-debug.apk`.

## Limitações conhecidas

- O APK depende de internet e de um servidor OpenJarvis ativo para a IA principal.
- O servidor deve oferecer o endpoint e o modelo selecionado; o app não instala nem hospeda modelos.
- Voz em segundo plano, chamadas e controle total de outros aplicativos não são garantidos pelo Android.
- WhatsApp continua limitado às integrações explicitamente permitidas pelo Android e pelo próprio WhatsApp.
- Nenhum APK é considerado validado em aparelho real até passar por testes em um dispositivo Android.


## Estado da compilação

A automação instala explicitamente Android Platform 35, Build Tools 35.0.0 e Gradle 8.9 antes de gerar o APK Debug.
