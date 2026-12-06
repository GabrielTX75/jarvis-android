# JARVIS Android — IA direta pelo celular

Este ramo prioriza o **APK Android**, sem servidor próprio e sem executar modelos de IA no telefone. O aplicativo se conecta diretamente aos provedores oficiais Groq ou Gemini pela internet.

## Arquitetura

- **Android:** Kotlin + WebView segura, interface escura com núcleo de partículas, voz pt-BR, síntese de voz, histórico e memória local.
- **IA:** Groq ou Gemini por endpoints oficiais compatíveis com Chat Completions.
- **Memória:** histórico e memórias locais permanecem no aparelho; o contexto necessário à resposta é enviado ao provedor escolhido.
- **Segredos:** chaves Groq e Gemini são armazenadas no cofre criptografado do Android. Não coloque chaves privadas no código, no APK ou no repositório.
- **Privacidade:** as mensagens enviadas são processadas pelo provedor selecionado, conforme os termos e a política desse serviço.

## Configuração no APK

Em Menu → Inteligência artificial e APIs:

1. Escolha **Groq** ou **Gemini** em Cérebro principal.
2. O aplicativo preenche o endpoint e o modelo inicial sugerido. O modelo pode ser alterado se o provedor não o disponibilizar para sua conta.
3. Abra o cofre e salve a chave correspondente: Groq API Key ou Gemini API Key.
4. Teste a conexão. O Android pede confirmação ao configurar um novo endpoint remoto.

Endpoints padrão:
- Groq: `https://api.groq.com/openai/v1/chat/completions`
- Gemini: `https://generativelanguage.googleapis.com/v1beta/openai/chat/completions`

Modelos iniciais sugeridos:
- Groq: `openai/gpt-oss-120b`
- Gemini: `gemini-3.8-flash`

A disponibilidade dos modelos, limites gratuitos e custos dependem do provedor e da conta. Não habilite faturamento nem contrate serviços sem autorização do responsável.

## Segurança

- O APK não contém chaves de API embutidas.
- As chaves são lidas no lado nativo e ficam no armazenamento criptografado do Android.
- O endpoint remoto precisa usar HTTPS.
- Nunca envie sua chave de API em mensagens, capturas de tela, arquivos públicos ou commits do GitHub.
- A confirmação do endpoint ajuda a evitar que mensagens e chaves sejam enviadas a um servidor desconhecido.

## Compilar o APK

O workflow de GitHub Actions compila o APK Debug e publica o artefato para download em cada execução. O APK Debug é para testes; uma versão de distribuição precisa de assinatura de release própria.

Também é possível compilar localmente com JDK 17, Android SDK 35 e Gradle 8.9:

```bash
gradle assembleDebug
```

Saída: `app/build/outputs/apk/debug/app-debug.apk`.

## Limitações conhecidas

- A IA principal depende de internet e de uma chave válida no provedor escolhido.
- A memória local não significa que a IA funciona sem internet.
- Voz em segundo plano, chamadas e controle de outros aplicativos não são garantidos pelo Android.
- WhatsApp continua limitado às integrações explicitamente permitidas pelo Android e pelo próprio WhatsApp.
- Nenhum APK é considerado validado em aparelho real até passar por testes em um dispositivo Android.

## Referências oficiais

- Groq OpenAI compatibility: https://console.groq.com/docs/openai
- Groq API reference: https://console.groq.com/docs/api-reference
- Gemini API: https://ai.google.dev/gemini-api/docs/openai
