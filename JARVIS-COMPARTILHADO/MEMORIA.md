# JARVIS MEMORY CORE — organização da pasta

## Pasta principal

O JARVIS EXE usa a pasta visível `Documentos/JARVIS` no perfil do usuário do Windows.

```text
Documentos/
└── JARVIS/
    ├── configuracoes/
    │   ├── settings.json
    │   └── lembretes.json
    ├── memoria/
    │   └── memoria.dpapi
    ├── pessoas/
    ├── projetos/
    ├── historico/
    │   └── auditoria.jsonl
    └── backups/
```

As pastas vazias são criadas automaticamente. O arquivo de memória do EXE continua protegido pelo DPAPI do Windows; não é texto puro. Por isso, copiar apenas `memoria.dpapi` para outro computador ou para o Android não permite descriptografá-lo.

## Migração segura do EXE

Na primeira inicialização após esta versão, o JARVIS cria a estrutura e copia os arquivos antigos de `%APPDATA%/Jarvis` para os novos destinos. A cópia antiga não é apagada. Arquivos existentes no novo destino nunca são sobrescritos.

## Regras de organização

- Preferências e configurações ficam em `configuracoes/`.
- Fatos pessoais ficam em `memoria/`.
- Pessoas e relações ficam em `pessoas/`.
- Projetos ficam em `projetos/`.
- Registros técnicos ficam em `historico/`.
- Cópias de segurança ficam em `backups/`.
- Não salvar senhas, tokens ou chaves de API na memória factual.
- Não apagar nem substituir dados existentes durante a migração.

## Estado Android

O APK ainda mantém os fatos no armazenamento criptografado privado do Android (`EncryptedSharedPreferences`). A conexão com uma pasta compartilhada escolhida pelo usuário, com criptografia portátil e importação/exportação validada, é uma etapa separada; não deve ser simulada gravando dados pessoais em JSON aberto no armazenamento público.

## Compatibilidade entre dispositivos

O formato lógico deve preservar texto, categoria, data de criação e versão do esquema. A transferência entre Windows e Android só deve ser ativada com um formato portátil criptografado e uma chave definida pelo usuário. DPAPI e Android Keystore são proteções locais diferentes e não são intercambiáveis.
