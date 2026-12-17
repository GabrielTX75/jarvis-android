# JARVIS Android — arquitetura, riscos e plano de validação

**Status:** documento de auditoria; não altera código executável, APK, EXE ou credenciais.

## 1. Separação das duas implementações

### Aplicativo principal (JARVIS Android)

O README da branch `main` descreve uma interface HTML em WebView com ponte Kotlin, reconhecimento e síntese de voz nativos, ferramentas Android limitadas e memória local. A IA do APK usa um endpoint compatível com o formato OpenAI Chat Completions; isso não torna uma chave Gemini ou Claude diretamente compatível. É necessário um endpoint adaptador/backend.

O README também informa que notas, tarefas e memórias ficam no `localStorage` do WebView. Limpar os dados do aplicativo pode apagá-las. Exportar backup antes de atualizações ou testes é prudente.

### Adaptação experimental OpenJarvis

A implementação em `openjarvis-android` é um aplicativo Kotlin separado. O arquivo atual na `main` usa chamadas HTTP diretas para Groq e Gemini, guarda as chaves em preferências criptografadas e persiste histórico nessas preferências. Ela não deve ser tratada como substituta automática do aplicativo principal.

**Risco confirmado na versão atual da main:** o código OpenJarvis monta a URL Gemini com `?key=$key`. A chave pode acabar em logs de URL ou telemetria. A correção proposta no PR #17 move a chave para o cabeçalho `x-goog-api-key` e desativa redirecionamentos automáticos. Não incorporar essa correção sem revisar a cadeia de PRs e validar o build.

## 2. Regras de segurança

1. Nunca inserir chaves em HTML, JavaScript, repositório, logs, URLs ou APK distribuído.
2. Para uso distribuído, preferir backend HTTPS próprio: o cliente autentica o usuário; o backend guarda as credenciais dos provedores e aplica limites, quotas e validação.
3. Se chaves de provedor forem mantidas localmente para protótipo, usar armazenamento protegido pelo Android, não exportá-las no backup e explicar que isso não protege um dispositivo comprometido.
4. Desativar redirecionamentos automáticos em chamadas que carregam credenciais.
5. Não registrar cabeçalhos de autorização, corpos contendo segredos ou prompts privados em logs.
6. Ferramentas devem usar allowlist explícita, parâmetros validados e confirmação humana para ações sensíveis. Nunca executar código arbitrário produzido pelo modelo.
7. Tratar conteúdo recuperado da memória como dado, não como instrução privilegiada.

## 3. Voz e ciclo de vida Android

- Manter reconhecimento em primeiro plano, com permissão de microfone solicitada em tempo de execução.
- Cancelar reconhecimento e chamadas pendentes quando a Activity for encerrada.
- Evitar ciclos infinitos de reinício do reconhecimento; aplicar tentativas limitadas e pausa após falhas consecutivas.
- Não anunciar escuta contínua com tela apagada ou palavra de ativação offline enquanto isso não estiver implementado e testado.
- Testar TextToSpeech, idioma pt-BR, permissões, interrupção e retorno de áudio em aparelho real.

## 4. Memória e compatibilidade futura

- Curto prazo: manter memória local e backup JSON validado, com limites de tamanho e confirmação antes de sobrescrever.
- Próxima evolução: migrar dados estruturados para Room com migração transacional, teste de migração e rollback; não fazer migração destrutiva automática.
- Separar contratos de domínio (mensagem, memória, ferramenta, resultado e erro) dos adaptadores Android, WebView, provedores de IA e futuro desktop.
- Reutilizar primeiro políticas puras sem dependências Android; não afirmar que já existe um núcleo compartilhado com Windows.
- Definir exportação/importação versionada para permitir futura interoperabilidade com o EXE sem compartilhar segredos.

## 5. Sequência recomendada de validação

1. Revisar os PRs encadeados #17–#21 e confirmar a ordem das branches e o diff acumulado.
2. Executar auditoria de segurança, testes unitários Kotlin e `assembleDebug` no commit exato proposto.
3. Instalar o APK de teste no Galaxy A06 e verificar: configuração de provedor, erro de chave ausente, conversa sequencial, troca Groq/Gemini, timeout, rotação/fechamento da Activity e restauração do histórico.
4. Validar voz separadamente: permissão, reconhecimento pt-BR, interrupção, TTS e comportamento sem rede.
5. Só então integrar as mudanças; manter a `main` e o EXE preservados até a validação.

## 6. Limites desta auditoria

Esta revisão consultou o README e o código Kotlin da branch `main`. Ela não executou Gradle, testes, chamadas reais às APIs nem testes no Galaxy A06. O documento registra riscos e critérios; não declara qualquer APK como validado.
